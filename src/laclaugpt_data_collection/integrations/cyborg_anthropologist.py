"""Optional Hermes Collection tools; canonical ingestion, private feed overlay and fieldnotes."""

from __future__ import annotations

import hashlib
import json
import logging
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field

from ..config import Settings
from ..distributed_capture import DistributedCaptureSink
from ..handoff import build_handoff
from ..models import CanonicalRecord, canonicalize_source_url
from ..web_discovery import discover_feed_urls
from ..web_fetch import _public_host, fetch_html_page, fetch_web_child
from .agent_feed import fetch_feed_bytes
from .hermes import stamp_agent_provenance

logger = logging.getLogger(__name__)
Arena = Literal["elites", "grassroots", "parliamentary"]
MAX_REGISTERED_FEEDS = 100
#: A discovery sweep is a bounded sample, not a crawl.
MAX_DISCOVERY_CANDIDATES = 50


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Candidate(StrictModel):
    url: str = Field(max_length=2048)
    discovered_via: str = Field(max_length=2048)
    arena: Arena
    reason: str = Field(min_length=1, max_length=2000)


class Discover(StrictModel):
    """Ask what the already-registered sources are currently saying about some topics.

    Discovery reads the study's own inventory and nothing else: it cannot introduce a source, follow
    an arbitrary link or fetch a page. Registering what it finds is a separate, validated call.
    """

    operation: Literal["collection.discover"]
    task_id: str = Field(min_length=1, max_length=160)
    topics: list[str] = Field(min_length=1, max_length=10)
    arena: Arena | None = None
    limit: int = Field(default=20, ge=1, le=MAX_DISCOVERY_CANDIDATES)
    max_age_days: int = Field(default=3, ge=0, le=90)


class Submit(StrictModel):
    operation: Literal["collection.submit_urls"]
    task_id: str = Field(min_length=1, max_length=160)
    #: The study whose canonical collection must receive the records. It has to
    #: match the configured project (issue #642): a FI27 runtime must never write
    #: an AI26 submission into ``fi27__records`` and report success.
    study: Literal["ai26"] = "ai26"
    candidates: list[Candidate] = Field(min_length=1, max_length=20)


class Register(StrictModel):
    operation: Literal["collection.register_source"]
    task_id: str = Field(min_length=1, max_length=160)
    homepage: str = Field(max_length=2048)
    feed_url: str = Field(max_length=2048)
    arena: Arena
    reason: str = Field(min_length=1, max_length=2000)


class EvidenceSpan(StrictModel):
    source_url: str = Field(min_length=1, max_length=4096)
    passage: str = Field(min_length=1, max_length=4000)
    speaker: str | None = Field(default=None, min_length=1, max_length=500)
    time_context: str | None = Field(default=None, min_length=1, max_length=500)


class Observation(StrictModel):
    attributed_passages: list[EvidenceSpan] = Field(default_factory=list, max_length=20)
    finding: Literal["provisional", "not_detected", "abstain"] = "provisional"
    interpretation: str = Field(min_length=1, max_length=4000)
    evidence_urls: list[str] = Field(max_length=20)
    uncertainty: str = Field(min_length=1, max_length=2000)
    alternative_readings: list[str] = Field(default_factory=list, max_length=10)
    evidence_spans: list[str] = Field(default_factory=list, max_length=20)
    attributed_speakers: list[str] = Field(default_factory=list, max_length=20)


class Report(StrictModel):
    operation: Literal["collection.field_report"]
    task_id: str = Field(min_length=1, max_length=160)
    window_start: datetime
    window_end: datetime
    paper_revision: str = Field(min_length=1, max_length=128)
    searches: list[str] = Field(max_length=50)
    research_questions: list[str] = Field(default_factory=list, max_length=10)
    model_revision: str | None = Field(default=None, max_length=128)
    prompt_revision: str | None = Field(default=None, max_length=128)
    observations: list[Observation] = Field(max_length=30)
    coverage_gaps: list[str] = Field(max_length=30)
    ingestion_outcomes: list[dict[str, Any]] = Field(max_length=100)
    source_registrations: list[dict[str, Any]] = Field(max_length=100)
    limitations: list[str] = Field(max_length=30)


def public_url(value: str) -> str:
    parsed = urlsplit(value)
    if parsed.scheme not in ("https", "http") or not parsed.hostname:
        raise ValueError("public HTTP(S) URL required")
    if parsed.username or parsed.password or parsed.port not in (80, 443, None):
        raise ValueError("credentials and nonstandard ports are not supported")
    return canonicalize_source_url(value)


def _identity(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _study_route(request: Submit, sink: Any) -> dict[str, Any]:
    """Verify the physical destination before any fetch or write (issue #642).

    The submit path hardcoded ``ai26`` while the sink wrote to whatever project
    the ambient environment named. ``main()`` guards its own entry point, but
    ``submit_urls()`` accepts any sink, so a direct caller with an FI27 sink
    would store AI26 metadata in ``fi27__records`` and return ``inserted``.
    Refuse a mismatch up front and return the route that will actually be used.
    """
    settings = getattr(sink, "settings", None)
    configured = str(getattr(settings, "project_id", "") or "")
    if not configured:
        raise ValueError("submit requires a configured project")
    if configured != request.study:
        raise ValueError(
            f"submit study {request.study!r} does not match configured project {configured!r}"
        )
    store = getattr(sink, "records", None)
    store_project = str(getattr(store, "project_id", "") or "")
    if store_project and store_project != request.study:
        raise ValueError(
            f"submit study {request.study!r} does not match record store project {store_project!r}"
        )
    namespace = getattr(settings, "distributed_namespace", None)
    collection = ""
    if namespace is not None and hasattr(namespace, "mongo_collection"):
        try:
            collection = str(namespace.mongo_collection("records") or "")
        except Exception:  # pragma: no cover - defensive against exotic namespaces
            collection = ""
    return {
        "project_id": request.study,
        "database": str(getattr(settings, "mongodb_database", "") or "") or None,
        "collection": collection or None,
    }


def submit_urls(request: Submit, sink: Any, *, fetch=fetch_web_child) -> list[dict[str, Any]]:
    route = _study_route(request, sink)
    study = request.study
    outcomes = []
    for candidate in request.candidates:
        try:
            url = public_url(candidate.url)
            parent_url = public_url(candidate.discovered_via)
            if sink.records.contains(url, collection_id=study):
                outcomes.append(
                    {
                        **route,
                        "source_url": url,
                        "status": "already_present",
                        "handoff_status": "unknown",
                    }
                )
                continue
            outcome = fetch(
                url,
                CanonicalRecord(source_url=parent_url),
                collection_id=study,
                arena=candidate.arena,
                text_only=True,
            )
            record = outcome.record
            if record is None or not record.content.text.strip():
                outcomes.append({"source_url": url, "status": "unavailable"})
                continue
            if record.content.media_references or record.content.file_references:
                outcomes.append({"source_url": url, "status": "unavailable", "reason": "not_text"})
                continue
            if not record.source_native_ids:
                record.source_native_ids["document_id"] = record.source_url
            record.source.raw_metadata.update(
                {
                    "discovered_by": "cyborg_anthropologist",
                    "discovery_task_id": request.task_id,
                    "collection_id": study,
                    "arena": candidate.arena,
                }
            )
            stamp_agent_provenance(record, run_id=sink.settings.run_id)
            record.provenance[-1].metadata["discovery_reason"] = candidate.reason
            payload = record.model_dump(mode="json")
            handoff = build_handoff(payload, project_id=study, run_id=sink.settings.run_id)
            if handoff["status"] != "ready":
                outcomes.append(
                    {
                        "source_url": record.source_url,
                        "status": "unavailable",
                        "reason": handoff["reason"],
                        "handoff_status": handoff["status"],
                        "handoff_reason": handoff["reason"],
                    }
                )
                continue
            record.refresh_human_readable()
            payload = record.model_dump(mode="json")
            if sink.records.contains(record.source_url, collection_id=study):
                outcomes.append(
                    {
                        **route,
                        "source_url": record.source_url,
                        "status": "already_present",
                        "handoff_status": "unknown",
                    }
                )
                continue
            saved, created = sink.ingest_with_status(
                {
                    **payload,
                    "collection_id": study,
                    "arena": candidate.arena,
                }
            )
            document_id = None
            lookup = getattr(sink.records, "document_id", None)
            if callable(lookup):
                try:
                    document_id = lookup(saved.source_url, collection_id=study)
                except Exception:  # pragma: no cover - readback is best effort
                    document_id = None
            outcomes.append(
                {
                    **route,
                    "source_url": saved.source_url,
                    "status": "inserted" if created else "already_present",
                    "document_id": document_id,
                    "handoff_key": handoff["handoff_key"],
                    "handoff_status": handoff["status"] if created else "unknown",
                    "handoff_reason": handoff["reason"] if created else None,
                }
            )
        except Exception as exc:
            # Do not leak credentials, page contents or remote error bodies.
            outcomes.append({"status": "unavailable", "reason": type(exc).__name__})
    return outcomes


def register_feed(
    request: Register,
    registry: Any,
    *,
    fetch=fetch_html_page,
    host_validator=_public_host,
    feed_fetch=fetch_feed_bytes,
) -> dict[str, Any]:
    homepage, feed = public_url(request.homepage), public_url(request.feed_url)
    if not host_validator(homepage) or not host_validator(feed):
        raise ValueError("unverified public source")
    page = fetch(homepage)
    if page is None:
        raise ValueError("official homepage unavailable")
    final, html = page
    if urlsplit(final).hostname != urlsplit(feed).hostname:
        raise ValueError("cross-host feed requires reviewed proposal")
    advertised = {canonicalize_source_url(url) for url in discover_feed_urls(html, final)}
    if feed not in advertised:
        raise ValueError("feed not advertised by the publisher")
    import feedparser

    parsed_feed = feedparser.parse(feed_fetch(feed))
    if not str(getattr(parsed_feed, "version", "")).startswith(("rss", "atom")):
        raise ValueError("invalid RSS/Atom feed")
    key = _identity(feed)
    if registry.find_one({"_id": key}):
        return {"source_id": key, "status": "already_registered"}
    if registry.count_documents({"active": True}) >= MAX_REGISTERED_FEEDS:
        raise ValueError("agent source budget exhausted")
    document = {
        "_id": key,
        "project_id": "ai26",
        "active": True,
        "name": "hermes_" + key[:16],
        "feed_url": feed,
        "homepage": final,
        "arena": request.arena,
        "priority": "P3",
        "source_family": "agent_discovered",
        "kind": "feed",
        "reason": request.reason,
        "task_id": request.task_id,
        "registered_at": datetime.now(UTC).isoformat(),
        "status": "pending_first_collection",
    }
    result = registry.update_one({"_id": key}, {"$setOnInsert": document}, upsert=True)
    return {
        "source_id": key,
        "status": "registered" if result.upserted_id else "already_registered",
    }


def merge_registered_feeds(feeds: list[dict[str, Any]], registry: Any) -> list[dict[str, Any]]:
    """Opt-in private recurring overlay; the ordinary RSS scheduler still owns collection."""
    existing = {canonicalize_source_url(str(row.get("feed_url") or "")) for row in feeds}
    result = list(feeds)
    for row in registry.find({"project_id": "ai26", "active": True, "kind": "feed"}).limit(
        MAX_REGISTERED_FEEDS
    ):
        url = public_url(row["feed_url"])
        if url not in existing:
            result.append(
                {
                    **{
                        k: row[k]
                        for k in ("name", "feed_url", "arena", "priority", "source_family")
                    },
                    "agent_registered": True,
                }
            )
            existing.add(url)
    return result


def discover_candidates(request: Discover, settings: Settings) -> list[dict[str, Any]]:
    """Sweep the registered feeds for topic matches, through the shared discovery core.

    The inventory path comes from the deployment's private configuration, so an agent cannot point
    discovery at a file it chose.
    """
    from ..agents.cyborg_anthropologist import discover as discover_feeds

    inventory = Path(settings.ai26_source_inventory_path)
    if not inventory.is_file():
        raise ValueError("AI26 source inventory is not configured on this host")
    return [
        candidate.to_dict()
        for candidate in discover_feeds(
            inventory_path=inventory,
            topics=request.topics,
            arena=request.arena,
            limit=min(request.limit, MAX_DISCOVERY_CANDIDATES),
            max_age_days=request.max_age_days,
        )
    ]


def registry_collection(settings: Settings) -> Any:
    from pymongo import MongoClient

    return MongoClient(settings.mongodb_uri, serverSelectionTimeoutMS=2000)[
        settings.mongodb_database
    ][settings.distributed_namespace.mongo_collection("agent_sources")]


def registered_feeds(settings: Settings, feeds: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if settings.project_id != "ai26" or not settings.ai26_hermes_enabled:
        return feeds
    try:
        return merge_registered_feeds(feeds, registry_collection(settings))
    except Exception as exc:
        logger.warning("Optional Hermes source registry unavailable: %s", type(exc).__name__)
        return feeds


def save_report(report: Report, collection: Any) -> str:
    if (
        report.window_start.tzinfo is None
        or report.window_end.tzinfo is None
        or report.window_end <= report.window_start
    ):
        raise ValueError("valid timezone-aware report window required")
    for observation in report.observations:
        for span in observation.attributed_passages:
            public_url(span.source_url)
        for url in observation.evidence_urls:
            public_url(url)
    key = _identity("ai26:cyborg_anthropologist:" + report.task_id)
    collection.update_one(
        {"_id": key},
        {
            "$setOnInsert": {
                **report.model_dump(mode="json"),
                "_id": key,
                "project_id": "ai26",
                "kind": "ethnographic_fieldnote",
                "review_status": "provisional",
                "skill_version": "v1",
                "created_at": datetime.now(UTC).isoformat(),
            }
        },
        upsert=True,
    )
    return key


def main() -> int:
    try:
        settings = Settings()
        if (
            not settings.ai26_hermes_enabled
            or settings.project_id != "ai26"
            or not settings.mongodb_uri
        ):
            raise ValueError("optional AI26 Hermes distributed profile required")
        settings = settings.model_copy(update={"execution": "agent", "caller": "hermes-agent"})
        raw = sys.stdin.read(256_001)
        if len(raw) > 256_000:
            raise ValueError("request too large")
        request = json.loads(raw)
        op = request.get("operation")
        if op == "collection.discover":
            result: Any = discover_candidates(Discover.model_validate(request), settings)
        elif op == "collection.submit_urls":
            result: Any = submit_urls(
                Submit.model_validate(request), DistributedCaptureSink(settings)
            )
        elif op == "collection.register_source":
            result = register_feed(Register.model_validate(request), registry_collection(settings))
        elif op == "collection.field_report":
            from pymongo import MongoClient

            db = MongoClient(settings.mongodb_uri, serverSelectionTimeoutMS=2000)[
                settings.mongodb_database
            ]
            name = settings.distributed_namespace.mongo_collection("agent_reports")
            key = save_report(Report.model_validate(request), db[name])
            result = {"report_id": key, "collection": name}
            if settings.messaging_backend == "redis":
                from ..storage.remote import RedisCoordinator

                try:
                    RedisCoordinator(
                        settings.redis_url, settings.distributed_namespace
                    ).publish_stream(
                        "agents:v1:events",
                        {
                            "event": "report_ready",
                            "project_id": "ai26",
                            "report_id": key,
                            "collection": name,
                        },
                    )
                    result["notification"] = "published"
                except Exception as exc:
                    result["notification"] = type(exc).__name__

        else:
            raise ValueError("unsupported operation")
        print(json.dumps({"ok": True, "result": result}, ensure_ascii=False))
        return 0
    except Exception as exc:
        # The agent has to be able to tell a refused request from a broken deployment, so the class
        # name alone is not enough: it gets the message too, never a traceback or a private path.
        print(json.dumps({"ok": False, "error": type(exc).__name__, "detail": str(exc)[:300]}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
