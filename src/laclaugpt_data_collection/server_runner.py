"""Linux-server non-browser collector for the first distributed AI26 test.

The initial server worker deliberately starts with RSS/Atom because feeds are the
highest-value, lowest-friction AI26 source family. It uses the same MongoDB,
Redis and S3/Allas distributed sink as Firefox collection on the laptop.
"""

from __future__ import annotations

import argparse
import json
import time
import tomllib
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .codebook_scope import partition_rows
from .collectors.rss import RSSCollector
from .config import Settings
from .language import unlabelled_language_warning
from .models import CanonicalRecord


class Phase0MongoStore:
    """Minimal MongoDB adapter for the legacy Phase 0 analysis contract."""

    def __init__(
        self,
        uri: str,
        database: str,
        project_id: str,
        *,
        connect_timeout_ms: int = 2000,
        client_factory: Any | None = None,
    ) -> None:
        if not uri:
            raise RuntimeError("MongoDB URI is required")
        if client_factory is None:
            try:
                from pymongo import MongoClient

                client_factory = MongoClient
            except ImportError as exc:  # pragma: no cover - optional dependency
                raise RuntimeError(
                    "Install laclaugpt-data-collection[distributed] for MongoDB"
                ) from exc
        self.collection_name = f"laclaugpt2_{project_id}_scraper_collection"
        client = client_factory(uri, serverSelectionTimeoutMS=connect_timeout_ms)
        self._collection = client[database][self.collection_name]
        self._collection.create_index("source_url", unique=True, name="source_url_unique")
        self._collection.create_index("document_id", name="document_id")
        self._collection.create_index("source_date", name="source_date")

    def upsert(self, record: CanonicalRecord) -> bool:
        """Persist idempotently, returning True when a new document was created (#222)."""
        metadata = record.source.raw_metadata
        source_title = str(metadata.get("source_title") or record.content.title or "").strip()
        source_name = str(metadata.get("source_name") or "").strip()
        actor_name = str(metadata.get("actor_name") or record.source.author or source_name).strip()
        document_id = str(record.source_native_ids.get("document_id") or record.source_url)
        fields = {
            "document_id": document_id,
            "source_url": record.source_url,
            "source_text": record.content.text,
            "source_title": source_title,
            "source_date": record.source.created_at,
            "source_name": source_name,
            "source_type": record.source.source_type or record.source.platform or "rss",
            "actor_name": actor_name,
            "arena": str(metadata.get("arena") or ""),
            "project": str(metadata.get("collection_id") or ""),
        }
        # Identity is the stable document id when one is known, so a re-collected
        # article updates in place; source_url remains the canonical identity anchor.
        # Report whether the document was newly created (issue #222): update_one's
        # own result distinguishes an upserted insert from a matched update.
        result = self._collection.update_one(
            {"document_id": document_id},
            {"$set": fields},
            upsert=True,
        )
        return result.upserted_id is not None


def phase0_collection_name(project_id: str) -> str:
    """Return the MongoDB collection the Phase 0 analysis core reads.

    Defined in one place (``phase0_mongo``) so collection and analysis cannot drift
    apart; re-exported here because this module is the Phase 0 collection entry
    point and callers import the contract from it.
    """
    from .phase0_mongo import phase0_collection_name as _name

    return _name(project_id)


def phase0_document(record: Any, *, project_id: str = "") -> dict[str, Any]:
    """Return the flat Phase 0 document for a collected record.

    The Phase 0 analysis core reads flat fields (``source_text``, ``source_title``,
    ``source_date``, ``source_name``, ``source_type``, ``actor_name``, ``arena``,
    ``language``) rather than the nested canonical record, so this is the projection
    across that boundary. The field set is deliberately small and explicit: it is the
    contract Phase 0 analysis reads, not a copy of the canonical model.
    """

    def as_mapping(value: Any) -> dict[str, Any]:
        if value is None:
            return {}
        if isinstance(value, dict):
            return value
        dumped = getattr(value, "model_dump", None)
        return dict(dumped()) if callable(dumped) else {}

    top = as_mapping(record)
    source = as_mapping(top.get("source"))
    content = as_mapping(top.get("content"))
    metadata = as_mapping(source.get("raw_metadata"))

    document_id = str(top.get("document_id") or "")
    if not document_id:
        native = as_mapping(top.get("source_native_ids"))
        document_id = str(native.get("document_id") or "") or str(top.get("source_url") or "")
    source_url = str(top.get("source_url") or source.get("url") or "")
    title = str(content.get("title") or top.get("title") or "")
    actor_name = str(
        top.get("actor_name") or metadata.get("actor_name") or source.get("author") or ""
    )

    return {
        "document_id": document_id,
        "source_url": source_url,
        "source_text": str(content.get("text") or top.get("text") or ""),
        "source_title": title,
        "title": title,
        "source_date": str(source.get("created_at") or top.get("source_date") or ""),
        "source_name": str(metadata.get("source_name") or top.get("source_name") or ""),
        "source_type": str(top.get("source_type") or source.get("source_type") or "rss"),
        "actor_name": actor_name,
        "language": str(content.get("language") or source.get("language") or ""),
        "arena": str(metadata.get("arena") or top.get("arena") or ""),
    }


def load_feed_manifest(path: str | Path) -> list[dict[str, Any]]:
    """Load and validate the public/private `[[feed]]` source-manifest convention."""
    manifest = Path(path)
    data = tomllib.loads(manifest.read_text(encoding="utf-8"))
    feeds = data.get("feed") or []
    if not isinstance(feeds, list):
        raise ValueError("source manifest 'feed' must be an array of tables")
    rows: list[dict[str, Any]] = []
    for index, entry in enumerate(feeds, start=1):
        if not isinstance(entry, dict):
            raise ValueError(f"source manifest feed #{index} must be a table")
        enabled = entry.get("enabled", True)
        if not isinstance(enabled, bool):
            raise ValueError(f"source manifest feed #{index} enabled must be boolean")
        if not enabled:
            continue
        name = str(entry.get("name") or "").strip()
        feed_url = str(entry.get("feed_url") or "").strip()
        if not name:
            raise ValueError(f"source manifest feed #{index} requires a name")
        parsed = urlsplit(feed_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError(f"source manifest feed {name!r} requires an http(s) feed_url")
        priority = str(entry.get("priority") or "").strip()
        if priority and priority not in {"P1", "P2", "P3"}:
            raise ValueError(f"source manifest feed {name!r} priority must be P1, P2 or P3")
        rows.append(dict(entry))
    return rows


def _stamp_source_metadata(
    record: Any,
    feed: dict[str, Any],
    *,
    collection_id: str,
    worker_id: str,
) -> CanonicalRecord:
    record.source.raw_metadata["collection_id"] = collection_id
    record.source.raw_metadata["source_name"] = str(feed.get("name") or "")
    record.source.raw_metadata["source_family"] = str(feed.get("source_family") or "")
    record.source.raw_metadata["actor_name"] = str(feed.get("actor_name") or "")
    record.source.raw_metadata["sampling_priority"] = str(feed.get("priority") or "")
    arena = str(feed.get("arena") or "")
    if arena:
        record.source.raw_metadata["arena"] = arena
    # #296: a row that declares it links at an aggregator says so once, here.
    from .source_identity import apply_source_identity

    record.source.raw_metadata.update(apply_source_identity(record, feed))
    # #294: a row-level `language = "fi"` fills an empty record language; a
    # value the feed or platform already provided is never overwritten.
    from .language import apply_declared_language

    language_method = apply_declared_language(record, str(feed.get("language") or ""))
    if record.provenance:
        metadata = record.provenance[-1].metadata
        metadata["collection_id"] = collection_id
        metadata["worker_id"] = worker_id
        metadata["source_name"] = str(feed.get("name") or "")
        if arena:
            metadata["arena"] = arena
        if language_method:
            metadata["language_method"] = language_method
            metadata["language_declared_by"] = "manifest_row"
    from .language import stamp_language_status

    stamp_language_status(record)
    record.refresh_human_readable()
    return record


def collect_rss_records(
    feeds: list[dict[str, Any]],
    *,
    collection_id: str,
    worker_id: str,
    per_feed_limit: int = 20,
    record_budget: int | None = None,
    counts_toward_budget: Any | None = None,
    diagnostics: dict[str, Any] | None = None,
    news_already_collected: Any = None,
    news_should_poll: Any = None,
    news_claim_url: Any = None,
) -> tuple[list[CanonicalRecord], list[str]]:
    """Collect and annotate RSS records without touching distributed services.

    ``record_budget`` is the number of records the caller can actually store in
    this cycle (#293). Without it the whole feed window is fetched and the store
    loop then keeps only the first ``limit`` records, so every feed past that point
    costs an HTTP request whose records are guaranteed to be discarded -- and a
    feed in the tail of the window is polled hourly and stored never.

    The fetch therefore stops as soon as ``record_budget`` records that
    ``counts_toward_budget`` accepts (default: all of them) have been collected.
    The stop condition is deliberately the *store's* condition, not a raw item
    count: records the caller will skip for a reason of its own (the AI26
    publication floor) do not consume the budget, so the retained list is a prefix
    of what an unbounded fetch produced and the stored set is unchanged. A feed is
    never skipped while the budget is unfilled, so a short feed cannot starve the
    later feeds of the window.

    ``diagnostics``, when given, is filled with what the fetch actually did
    (``feeds_polled``, ``records_fetched``, ``record_budget``, ``stopped_early``)
    so a cycle report can show the saving instead of inferring it.
    """
    records: list[CanonicalRecord] = []
    warnings: list[str] = []
    accepted = 0
    polled = 0
    polled_names: list[str] = []
    stopped_early = False
    news_seen: set[str] = set()
    for feed in feeds:
        if feed.get("news_profile") and news_should_poll and not news_should_poll(feed):
            continue
        feed_url = str(feed["feed_url"])
        polled += 1
        polled_names.append(str(feed.get("name") or feed_url))
        if feed.get("news_profile"):
            from .collectors.news import collect_news

            result = collect_news(feed_url, str(feed["news_profile"]),
                                  limit=per_feed_limit, seen=news_seen,
                                  already_collected=news_already_collected or (lambda _: False),
                                  claim_url=news_claim_url or (lambda _: True))
        else:
            result = RSSCollector(
                [feed_url],
                max_items_per_feed=per_feed_limit,
                source_name=str(feed.get("name") or ""),
                **({"safe_agent_feed": True} if feed.get("agent_registered") else {}),
            ).collect()
        warnings.extend(result.warnings)
        for record in result.records:
            stamped = _stamp_source_metadata(
                record,
                feed,
                collection_id=collection_id,
                worker_id=worker_id,
            )
            records.append(stamped)
            if record_budget is None:
                continue
            if counts_toward_budget is not None and not counts_toward_budget(stamped):
                continue
            accepted += 1
            if accepted >= record_budget:
                stopped_early = True
                break
        if stopped_early:
            break
    if diagnostics is not None:
        diagnostics["feeds_polled"] = polled
        diagnostics["feeds_polled_names"] = polled_names
        diagnostics["records_fetched"] = len(records)
        diagnostics["record_budget"] = record_budget
        diagnostics["stopped_early"] = stopped_early
    return records, warnings


def _priority_rank(feed: dict[str, Any]) -> int:
    """Order feeds by declared sampling priority (unknown defaults to P2)."""
    return {"P1": 1, "P2": 2, "P3": 3}.get(str(feed.get("priority") or "").strip().upper(), 2)


def select_feed_window(
    feeds: list[dict[str, Any]],
    *,
    max_feeds: int,
    rotation: int = 0,
) -> list[dict[str, Any]]:
    """Pick a bounded feed window without permanently starving the manifest tail.

    A plain ``feeds[:max_feeds]`` slice means the same first rows are polled on
    every tick and everything after them is never collected, which silently
    narrows the study's source mix. Rotating the priority-ordered list by
    ``rotation`` positions guarantees that across successive ticks every
    manifest entry is eventually polled, while high-priority feeds stay at the
    front of each cycle. ``sorted`` is stable, so equal priorities keep their
    manifest order.
    """
    if max_feeds < 1:
        raise ValueError("max_feeds must be at least 1")
    if not feeds:
        return []
    ordered = sorted(feeds, key=_priority_rank)
    shift = rotation % len(ordered)
    rotated = ordered[shift:] + ordered[:shift]
    return rotated[:max_feeds]


def run_distributed_rss(
    settings: Settings,
    *,
    source_manifest: str | Path,
    collection_id: str | None = None,
    worker_id: str = "linux-server-rss",
    max_feeds: int = 10,
    per_feed_limit: int = 10,
    limit: int = 50,
    rotation: int | None = None,
) -> dict[str, Any]:
    """Run one bounded Phase 0 RSS batch and upsert directly to MongoDB."""
    if max_feeds < 1 or per_feed_limit < 1 or limit < 1:
        raise ValueError("max_feeds, per_feed_limit and limit must be at least 1")
    if not settings.mongodb_uri:
        raise RuntimeError("Phase 0 RSS collection requires LACLAUGPT_MONGODB_URI")

    routed_collection = collection_id or settings.project_id
    if rotation is None:
        rotation = int(time.time() // 3600) * max_feeds
    feeds = select_feed_window(
        load_feed_manifest(source_manifest),
        max_feeds=max_feeds,
        rotation=rotation,
    )
    records, warnings = collect_rss_records(
        feeds,
        collection_id=routed_collection,
        worker_id=worker_id,
        per_feed_limit=per_feed_limit,
    )

    store = Phase0MongoStore(
        settings.mongodb_uri,
        settings.mongodb_database,
        settings.project_id,
        connect_timeout_ms=settings.mongodb_connect_timeout_ms,
    )

    synced = 0
    records_new = 0
    records_updated = 0
    errors: list[str] = []
    for record in records[:limit]:
        try:
            created = store.upsert(record)
            if created:
                records_new += 1
            else:
                records_updated += 1
            synced += 1
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{record.source_url}: {str(exc)[:180]}")

    return {
        "status": "ok" if not errors else "partial",
        "project_id": settings.project_id,
        "collection_id": routed_collection,
        "worker_id": worker_id,
        "feeds_considered": len(feeds),
        "feed_names": [str(feed.get("name") or "") for feed in feeds],
        "records_collected": len(records),
        "records_synced": synced,
        "records_new": records_new,
        "records_updated": records_updated,
        "mongodb_collection": store.collection_name,
        "warnings": warnings,
        "errors": errors,
    }


def _news_collection_options(
    settings: Settings,
    news_feeds: list[dict[str, Any]],
    *,
    collection_id: str,
) -> dict[str, Any]:
    """Build the optional shared news deduplication and polling callbacks.

    Local collection needs no remote services. Distributed workers check MongoDB
    for already collected URLs and, when Redis is enabled, claim feeds and URLs
    for a bounded time so concurrent workers avoid redundant requests.
    """
    if not news_feeds or not settings.distributed_requested:
        return {}

    from .storage.remote import MongoRecordStore, RedisCoordinator

    news_store = MongoRecordStore(
        settings.mongodb_uri,
        settings.mongodb_database,
        collection=settings.distributed_namespace.mongo_collection("records"),
        project_id=settings.project_id,
        **({"source_contract": True} if getattr(settings, "mongodb_source_contract", False) else {}),
    )

    def already_collected(url: str) -> bool:
        return news_store.news_already_collected(url, collection_id=collection_id)

    options: dict[str, Any] = {"news_already_collected": already_collected}
    if settings.messaging_backend != "redis":
        return options

    import hashlib

    coordinator = RedisCoordinator(settings.redis_url, settings.distributed_namespace)

    def should_poll(feed: dict[str, Any]) -> bool:
        return coordinator.acquire_once(
            "news-feed:" + str(feed["name"]),
            ttl_seconds=max(60, int(feed.get("poll_interval_seconds", 7200))),
        )

    def claim_url(url: str) -> bool:
        return coordinator.acquire_once(
            "news-url:" + hashlib.sha256(url.encode()).hexdigest(), ttl_seconds=900,
        )

    options["news_should_poll"] = should_poll
    options["news_claim_url"] = claim_url
    return options


def run_phase1_rss(
    settings: Settings,
    *,
    study_config: str | Path,
    source_manifest: str | Path,
    collection_id: str | None = None,
    worker_id: str = "linux-server-rss",
    max_feeds: int = 10,
    per_feed_limit: int = 10,
    limit: int = 50,
    rotation: int | None = None,
    codebook_scope: Any = None,
) -> dict[str, Any]:
    """Run one bounded Phase 1 RSS batch through canonical local or distributed storage."""
    from .factory import build_record_store
    from .realtime import RealtimePolicy, parse_source_time, unparsed_source_time_warning

    if max_feeds < 1 or per_feed_limit < 1 or limit < 1:
        raise ValueError("max_feeds, per_feed_limit and limit must be at least 1")

    routed_collection = collection_id or settings.project_id
    if routed_collection != settings.project_id:
        raise ValueError("Phase 1 worker must use the configured project_id as collection_id")
    if rotation is None:
        rotation = int(time.time() // 3600) * max_feeds

    # AI26 has a study-specific realtime publication floor. Brazil26 and other
    # projects must not inherit that policy accidentally.
    policy = RealtimePolicy.ai26() if routed_collection == "ai26" else None

    def before_publication_floor(record: CanonicalRecord) -> bool:
        """Whether the study floor drops this record before it can be stored."""
        if policy is None or policy.publication_date_floor is None:
            return False
        published = parse_source_time(record.source.created_at)
        return bool(published and published < policy.publication_date_floor)

    manifest_feeds = load_feed_manifest(source_manifest)
    if codebook_scope is not None:
        # #222: the shared codebook decides which arenas this study collects. Out-of-scope
        # feeds are paused, not removed: their rows and history stay for a later resume.
        manifest_feeds, _paused_feeds = partition_rows(manifest_feeds, codebook_scope)
    # A deployment (or a test stub) that predates the agent flag must keep running the ordinary
    # scheduled collection: absence of the opt-in is "off", not an AttributeError.
    if getattr(settings, "ai26_hermes_enabled", False) and routed_collection == "ai26":
        from .integrations.cyborg_anthropologist import registered_feeds

        manifest_feeds = registered_feeds(settings, manifest_feeds)
    news_feeds = [feed for feed in manifest_feeds if feed.get("news_profile")]
    regular_feeds = [feed for feed in manifest_feeds if not feed.get("news_profile")]
    # Poll the news stratum before the rotating ordinary sources on each scheduled tick.
    feeds = news_feeds + select_feed_window(
        regular_feeds, max_feeds=max_feeds, rotation=rotation,
    )
    news_options = _news_collection_options(
        settings, news_feeds, collection_id=routed_collection,
    )
    # #293: fetch only what this cycle can store. `limit` is the store budget, and
    # records the study floor will drop do not consume it, so the fetch stops at
    # exactly the record the store loop would have stopped at: the stored set is
    # unchanged while the feeds past that point are no longer polled for nothing.
    fetch: dict[str, Any] = {}
    records, warnings = collect_rss_records(
        feeds,
        collection_id=routed_collection,
        worker_id=worker_id,
        per_feed_limit=per_feed_limit,
        record_budget=limit,
        counts_toward_budget=lambda record: not before_publication_floor(record),
        diagnostics=fetch,
        **news_options,
    )
    # #295: surface rejected publication dates without failing collection. This
    # runs on the FETCHED list, so it must stay below `collect_rss_records`.
    unparsed_time_warning = unparsed_source_time_warning(records)
    if unparsed_time_warning:
        warnings.append(unparsed_time_warning)

    # #294: a record stored without `source.language` cannot be used in the
    # language-stratified sample the paper promises, and until now the cycle said
    # nothing when a tag was lost. Report it, counted and by source. A warning,
    # not an error: collection itself succeeded.
    language_warning = unlabelled_language_warning(records)
    if language_warning:
        warnings.append(language_warning)

    synced = 0
    created = 0
    undetermined_stored = 0
    skipped_before_floor = 0
    errors: list[str] = []
    notification_errors: list[str] = []

    sink = None
    store = None
    if settings.distributed_requested:
        from .distributed_capture import DistributedCaptureSink

        sink = DistributedCaptureSink(settings)
        sink.assert_private_config(study_config)
        storage_mode = "distributed"
        storage_target = settings.distributed_namespace.mongo_collection("records")
    else:
        # Zero-infrastructure mode is first-class: CSV/SQLite/auto-local writes
        # the same canonical record without MongoDB, Redis, or S3.
        store = build_record_store(settings)
        storage_mode = "local"
        storage_target = type(store).__name__

    for record in records:
        if before_publication_floor(record):
            skipped_before_floor += 1
            continue
        if synced >= limit:
            break
        if record.provenance:
            provenance = record.provenance[-1]
            provenance.metadata["caller"] = settings.caller
            provenance.metadata["execution"] = settings.execution
            if settings.run_id and not provenance.run_id:
                provenance.run_id = settings.run_id
        try:
            if sink is not None:
                payload = record.model_dump(mode="json")
                payload["collection_id"] = routed_collection
                arena = str(record.source.raw_metadata.get("arena") or "")
                if arena:
                    payload["arena"] = arena
                _, record_created = sink.ingest_with_status(payload)
            else:
                assert store is not None
                record_created = store.upsert(record)
            synced += 1
            if record.source.raw_metadata.get("language_status") == "undetermined":
                undetermined_stored += 1
            if record_created:
                created += 1
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{record.source_url}: {str(exc)[:180]}")

    if sink is not None:
        notification_errors = list(sink.notification_errors)

    return {
        "status": "ok" if not errors else "partial",
        "project_id": settings.project_id,
        "collection_id": routed_collection,
        "worker_id": worker_id,
        "feeds_considered": len(feeds),
        "feeds_in_manifest": len(manifest_feeds),
        "feed_window_rotation": rotation,
        "feeds_polled": int(fetch.get("feeds_polled", len(feeds))),
        "fetch_stopped_early": bool(fetch.get("stopped_early", False)),
        "feed_names": [str(feed.get("name") or "") for feed in feeds],
        # #293: the feeds actually polled this cycle. `feed_names` is the window;
        # the fetch stops at the record budget, so the two can differ. Logging both
        # makes per-feed cadence verifiable from the cycle log instead of inferred.
        "feeds_polled_names": list(fetch.get("feeds_polled_names") or []),
        "records_collected": len(records),
        "records_synced": synced,
        "language_undetermined_stored": undetermined_stored,
        "records_new": created,
        "records_updated": synced - created,
        "skipped_before_publication_floor": skipped_before_floor,
        "storage_mode": storage_mode,
        "storage_target": storage_target,
        "mongodb_collection": (
            settings.distributed_namespace.mongo_collection("records")
            if storage_mode == "distributed"
            else ""
        ),
        "warnings": warnings,
        "errors": errors,
        "notification_errors": notification_errors,
    }


def main(argv: list[str] | None = None) -> int:
    """Phase 1 canonical RSS entry point used by `laclaugpt-server-rss`.

    Writes nested CanonicalRecord documents through the distributed sink. Legacy Phase 0
    helpers remain available in this module for compatibility and rollback work;
    they are not used by the Laskin Phase 1 cron path.

    Returns non-zero when collection fails, so cron surfaces the fault.
    """
    from .config import Settings

    parser = argparse.ArgumentParser(description="Phase 1 RSS collection into canonical storage")
    parser.add_argument("--study-config", required=True)
    parser.add_argument("--source-manifest", required=True)
    parser.add_argument("--collection-id", default=None)
    parser.add_argument("--worker-id", default="laclaugpt-server-rss")
    parser.add_argument("--max-feeds", type=int, default=10)
    parser.add_argument("--per-feed-limit", type=int, default=10)
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--json", action="store_true", help="print the batch summary as JSON")
    args = parser.parse_args(argv)

    settings = Settings()
    try:
        summary = run_phase1_rss(
            settings,
            study_config=args.study_config,
            source_manifest=args.source_manifest,
            collection_id=args.collection_id,
            worker_id=args.worker_id,
            max_feeds=args.max_feeds,
            per_feed_limit=args.per_feed_limit,
            limit=args.limit,
        )
    except Exception as exc:  # noqa: BLE001 - report, do not traceback under cron
        print(f"[phase1] collection failed: {str(exc)[:200]}")
        return 1

    if args.json:
        print(json.dumps(summary, indent=2, default=str))
    else:
        print(
            f"[phase1] collected={summary['records_collected']} "
            f"synced={summary['records_synced']} "
            f"errors={len(summary['errors'])} "
            f"collection={summary.get('mongodb_collection', '')}"
        )
        for warning in summary["warnings"]:
            print(f"  warning: {warning}")
        for error in summary["errors"]:
            print(f"  error: {error}")
    return 0 if not summary["errors"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
