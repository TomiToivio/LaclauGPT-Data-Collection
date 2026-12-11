"""Bounded Phase 1 AI26 non-browser worker for Laskin.

The worker consumes the shared study/source manifest, never starts browser/X
collection, and writes every collected record through the canonical distributed
MongoDB/Redis/S3 plane. Machine identity is provenance only.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import socket
import time
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

from .codebook_scope import load_scope, partition_rows
from .codebook_scope import summary as scope_summary
from .collectors.arxiv import ArxivCollector
from .collectors.base import CollectionResult
from .collectors.bluesky import BlueskyCollector
from .collectors.mastodon import MastodonCollectionError, MastodonCollector
from .collectors.openalex import OpenAlexCollector
from .collectors.podcast import PodcastTranscriptCollector
from .collectors.rss import RSSCollector
from .collectors.youtube import TRANSCRIPT_LANGUAGES, YouTubeCollector, discover_channel_videos
from .config import Settings
from .distributed_capture import DistributedCaptureSink, HollowRecordError
from .distributed_jobs import (
    LASKIN_CAPABILITIES,
    LOCALHOST_CAPABILITIES,
    NON_BROWSER_KINDS,
    dispatch_claim,
    dispatch_finish,
)
from .language import unlabelled_language_warning
from .models import CanonicalRecord, CollectionProvenance, NormalizedRecord
from .plugins import RetryPolicy
from .realtime import RealtimePolicy, parse_source_time, unparsed_source_time_warning
from .server_runner import run_phase1_rss
from .web_discovery import discover_article_urls, discover_feed_urls
from .web_fetch import WebFetchOutcome, fetch_html_page, fetch_web_child

_BROWSER_ONLY_TABLES = {"x_account", "browser_source", "instagram_account", "tiktok_account"}

# A store outage is a declared degradation, not a crash (#440). These are the errors that
# mean "the canonical store is not reachable right now", as opposed to a record that failed
# to write for a reason worth a traceback.
try:  # pymongo is a core dependency; the guard keeps the module importable without it.
    from pymongo.errors import (
        AutoReconnect,
        ConnectionFailure,
        ServerSelectionTimeoutError,
    )

    STORE_UNAVAILABLE_ERRORS: tuple[type[BaseException], ...] = (
        ServerSelectionTimeoutError,
        ConnectionFailure,
        AutoReconnect,
    )
except ImportError:  # pragma: no cover - exercised only in a pymongo-less environment
    STORE_UNAVAILABLE_ERRORS = ()

_WEB_SOURCE_FEED_FALLBACKS = {
    "https://openai.com/news": "https://openai.com/news/rss.xml",
    # Microsoft AI blog (#251): the blog page has no scrapeable feed discovery on the
    # browser-free stage, so the verified feed is collected directly. Keyed without the
    # trailing slash because the lookup below rstrips it.
    "https://www.microsoft.com/en-us/ai/blog": "https://www.microsoft.com/en-us/ai/blog/feed/",
}

_NON_BROWSER_TABLES = (
    "web_source",
    "bluesky_account",
    "mastodon_account",
    "youtube_source",
    "threads_account",
    "telegram_channel",
    "scholarly_query",
)

# Optional dependency contract for configured source families. Keep this aligned with
# pyproject.toml's phase1-non-browser aggregate extra. Kinds absent here use core deps.
_OPTIONAL_DEPENDENCY_CONTRACT: dict[str, tuple[str, tuple[str, ...]]] = {
    "mastodon_account": ("mastodon", ("mastodon",)),
    "telegram_channel": ("telegram", ("telethon",)),
    "youtube_source": ("youtube", ("yt_dlp", "youtube_transcript_api")),
    "scholarly_query": ("documents", ("arxiv",)),
}


def _web_access_reason(outcome: WebFetchOutcome) -> str | None:
    """Describe observed access limitations, without guessing at transport fingerprints."""
    if outcome.status_code in (401, 403):
        return f"http_{outcome.status_code}"
    error = outcome.error.lower()
    if "certificate_verify_failed" in error or "certificate verify failed" in error:
        return "tls_self_signed" if "self-signed" in error else "tls_certificate_invalid"
    if error == "browser_refused":
        return "browser_refused"
    return None


class SourceJobError(RuntimeError):
    """Machine-readable failure of a configured source, not an empty result."""

    def __init__(self, reason: str, *, status_code: int | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.status_code = status_code


def preflight_optional_dependencies(jobs: list[dict[str, Any]]) -> list[str]:
    """Return loud setup errors for configured job kinds missing optional packages."""
    configured: dict[str, list[str]] = {}
    needs_arxiv = False
    for row in jobs:
        kind = str(row.get("kind") or "")
        if kind in _OPTIONAL_DEPENDENCY_CONTRACT:
            configured.setdefault(kind, []).append(str(row.get("name") or "unnamed"))
            if kind == "scholarly_query":
                services = {str(v).lower() for v in row.get("services") or []}
                # A job that names no backend at all keeps the historical requirement:
                # nothing says it will not fall through to the arXiv path.
                if not services or "arxiv" in services:
                    needs_arxiv = True

    errors: list[str] = []
    for kind, names in sorted(configured.items()):
        extra, modules = _OPTIONAL_DEPENDENCY_CONTRACT[kind]
        required = modules
        if kind == "scholarly_query":
            # Only the arXiv backend needs the 'documents' extra; the OpenAlex backend is
            # stdlib HTTP, so a manifest that declares openalex alone must not be blocked
            # by a package it does not use (#442).
            required = tuple(m for m in modules if m == "arxiv" and needs_arxiv)
            if not required:
                continue
        missing = [module for module in required if importlib.util.find_spec(module) is None]
        if missing:
            errors.append(
                f"missing optional extra '{extra}' for job kind '{kind}' "
                f"(configured jobs: {', '.join(names)}; missing modules: {', '.join(missing)})"
            )
    return errors


def load_collector_retry_policy(study_config: str | Path) -> RetryPolicy:
    """Read ``collector_defaults.retry`` from the study config (#212).

    The AI26 Laskin runner drives collectors directly rather than through
    ``PluginRunner``, so it must honour the same declared retry budget itself.
    Missing or malformed values fall back to the conservative defaults rather
    than failing a whole tick.
    """
    defaults = RetryPolicy()
    try:
        data = yaml.safe_load(Path(study_config).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return defaults
    if not isinstance(data, dict):
        return defaults
    retry = (data.get("collector_defaults") or {}).get("retry") or {}
    if not isinstance(retry, dict):
        return defaults

    def _positive(value: Any, fallback: int) -> int:
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            return fallback
        return parsed if parsed >= 1 else fallback

    def _non_negative(value: Any, fallback: float) -> float:
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            return fallback
        return parsed if parsed >= 0 else fallback

    return RetryPolicy(
        max_attempts=_positive(retry.get("max_attempts"), defaults.max_attempts),
        base_delay_seconds=_non_negative(
            retry.get("initial_backoff_seconds"), defaults.base_delay_seconds
        ),
        max_delay_seconds=_non_negative(
            retry.get("max_backoff_seconds"), defaults.max_delay_seconds
        ),
    )


def _retryable_http_status(exc: BaseException) -> int | None:
    """Return the HTTP status of a retryable arxiv/requests error, else None.

    ``requests`` is an optional dependency here, so its presence is not assumed:
    the arxiv ``HTTPError`` carries a plain ``status`` attribute and is handled
    without it.
    """
    try:
        import requests
    except ImportError:  # requests ships with the optional 'documents' extra
        requests = None
    if requests is not None and isinstance(exc, requests.exceptions.HTTPError):
        status = getattr(getattr(exc, "response", None), "status_code", None)
        return int(status) if status else None
    status = getattr(exc, "status", None)
    if isinstance(status, int) and 400 <= status < 600:
        return status
    return None


def _call_with_retry(
    func: Callable[[], Any], *, policy: RetryPolicy, is_retryable: Callable[[BaseException], bool]
) -> Any:
    """Call ``func`` with a bounded backoff, re-raising the last error when exhausted.

    Owned here at the orchestration boundary, exactly like ``PluginRunner`` does
    for plugin-driven collectors, so the AI26 Laskin path honours the study
    config's declared retry budget instead of silently costing a tick (#212).
    """
    attempts = max(1, policy.max_attempts)
    for attempt in range(1, attempts + 1):
        try:
            return func()
        except Exception as exc:  # noqa: BLE001 - re-raised unless retryable and budget remains
            if attempt >= attempts or not is_retryable(exc):
                raise
            time.sleep(policy.delay_for(attempt))
    raise AssertionError("unreachable")  # pragma: no cover


def load_non_browser_jobs(path: str | Path) -> list[dict[str, Any]]:
    data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    jobs: list[dict[str, Any]] = []
    for table in _NON_BROWSER_TABLES:
        rows = data.get(table) or []
        if not isinstance(rows, list):
            raise ValueError(f"source manifest {table!r} must be an array of tables")
        for row in rows:
            if not isinstance(row, dict) or row.get("enabled", row.get("active", True)) is False:
                continue
            jobs.append({"kind": table, **row})
    return jobs


def select_job_window(
    jobs: list[dict[str, Any]], *, max_jobs: int, rotation: int = 0
) -> list[dict[str, Any]]:
    if max_jobs < 1:
        raise ValueError("max_jobs must be at least 1")
    if not jobs:
        return []
    rank = {"P1": 1, "P2": 2, "P3": 3}
    ordered = sorted(jobs, key=lambda row: rank.get(str(row.get("priority", "P2")).upper(), 2))
    shift = rotation % len(ordered)
    return (ordered[shift:] + ordered[:shift])[:max_jobs]


def _stamp(record: CanonicalRecord, row: dict[str, Any], *, collection_id: str, worker_id: str):
    record.source.raw_metadata["collection_id"] = collection_id
    record.source.raw_metadata["source_name"] = str(row.get("name") or "")
    record.source.raw_metadata["source_family"] = str(row.get("source_family") or "")
    record.source.raw_metadata["sampling_priority"] = str(row.get("priority") or "")
    arena = str(row.get("arena") or "")
    if arena:
        record.source.raw_metadata["arena"] = arena
    # #296: a row that declares it links at an aggregator says so once, here.
    from .source_identity import apply_source_identity

    record.source.raw_metadata.update(apply_source_identity(record, row))
    if record.provenance:
        record.provenance[-1].metadata.update(
            {
                "collection_id": collection_id,
                "worker_id": worker_id,
                "source_name": str(row.get("name") or ""),
            }
        )
        if arena:
            record.provenance[-1].metadata["arena"] = arena
    # #294: a row-level `language = "fi"` fills an empty record language. It is
    # recorded as a DECLARATION (language_declared_by=manifest_row), never mixed
    # with an observed or detected tag, so the strata stay separable in analysis.
    from .language import apply_declared_language

    language_method = apply_declared_language(record, str(row.get("language") or ""))
    if language_method and record.provenance:
        record.provenance[-1].metadata["language_method"] = language_method
        record.provenance[-1].metadata["language_declared_by"] = "manifest_row"
    # Some institutional Bluesky posts have no declared language (#294).
    # Infer only from substantive text, preserving unknowns and provenance.
    if not record.source.language:
        from .language import resolve_language

        candidate = record.content.text or ""
        detected, method = resolve_language(candidate)
        if detected:
            record.source.language = detected
            record.source.raw_metadata["language_method"] = method
    from .language import stamp_language_status

    stamp_language_status(record)
    record.refresh_human_readable()
    return record


def _records_for_job(
    row: dict[str, Any],
    *,
    collection_id: str,
    worker_id: str,
    per_source_limit: int,
    retry_policy: RetryPolicy | None = None,
) -> tuple[list[CanonicalRecord], list[str]]:
    """Run one configured source and attach the same sampling metadata to its records."""

    def stamped_result(result: CollectionResult) -> tuple[list[CanonicalRecord], list[str]]:
        records = [
            _stamp(record, row, collection_id=collection_id, worker_id=worker_id)
            for record in result.records
        ]
        return records, list(result.warnings)

    kind = str(row["kind"])
    if kind == "bluesky_account":
        handle = str(row.get("handle") or "").strip()
        if not handle:
            raise SourceJobError("missing_handle")
        result = BlueskyCollector(actor=handle, max_results=per_source_limit).collect()
        return stamped_result(result)

    if kind == "scholarly_query":
        services = {str(v).lower() for v in row.get("services") or []}
        query = str(row.get("query") or "").strip()
        if not query:
            raise SourceJobError("missing_query")
        # #442: the left_techno_optimism stratum declares openalex/semantic_scholar/
        # socArXiv and had no backend for any of them, so the formation could never
        # collect. OpenAlex needs no key and no extra, so it is the executable path.
        if "openalex" in services:
            # OpenAlex search is relevance-ranked full text: it does not honour `AND`/`OR`
            # (the declared Boolean returns ~2M works, i.e. it matches on words alone), so a
            # stratum that needs a precise sample carries the executable form in
            # `openalex_query` and keeps the original Boolean as documentation (#442).
            openalex_query = str(row.get("openalex_query") or query).strip()
            result = _call_with_retry(
                lambda: OpenAlexCollector(openalex_query, max_results=per_source_limit).collect(),
                policy=retry_policy or RetryPolicy(),
                is_retryable=lambda exc: _retryable_http_status(exc) in (429, 500, 502, 503, 504),
            )
            return stamped_result(result)
        if "arxiv" not in services:
            raise SourceJobError("unsupported_scholarly_backend")
        # The arXiv endpoint rate-limits (HTTP 429) and occasionally 5xx's. The
        # library retries quickly and then gives up; without a bounded, backed-off
        # retry at this boundary a single transient status silently costs a tick's
        # scholarly records (#212).
        result = _call_with_retry(
            lambda: ArxivCollector(query, max_results=per_source_limit).collect(),
            policy=retry_policy or RetryPolicy(),
            is_retryable=lambda exc: _retryable_http_status(exc) in (429, 500, 502, 503, 504),
        )
        return stamped_result(result)

    if kind == "telegram_channel":
        from .collectors.telegram import TelegramCollector, collect_public_channel

        result = collect_public_channel(
            TelegramCollector(
                str(row.get("channel_url") or ""),
                limit=min(per_source_limit, 50),
                api_id=int(os.environ.get("LACLAUGPT_TELEGRAM_API_ID", "0")) or None,
                api_hash=os.environ.get("LACLAUGPT_TELEGRAM_API_HASH"),
                session=os.environ.get("LACLAUGPT_TELEGRAM_SESSION"),
            )
        )
        return stamped_result(result)

    if kind == "threads_account":
        from .collectors.threads import ThreadsCollector

        result = ThreadsCollector(
            str(row.get("handle") or ""),
            token=os.environ.get("LACLAUGPT_THREADS_ACCESS_TOKEN", ""),
            query=str(row.get("query") or ""),
            limit=min(per_source_limit, 50),
        ).collect()
        return stamped_result(result)

    if kind == "youtube_source":
        urls = row.get("video_urls") or ([] if not row.get("video_url") else [row["video_url"]])
        if not urls and row.get("channel_url"):
            urls = discover_channel_videos(
                str(row["channel_url"]), limit=min(per_source_limit, 100)
            )
        if not urls:
            raise SourceJobError("missing_video_urls")
        result = YouTubeCollector(
            [str(v) for v in urls],
            page_size=per_source_limit,
            transcript_only=True,
            caption_languages=tuple(row.get("caption_languages") or TRANSCRIPT_LANGUAGES),
        ).collect()
        return stamped_result(result)

    if kind == "web_source":
        if row.get("collector") == "eduskunta":
            from .collectors.eduskunta import collect_speeches

            result = collect_speeches(
                query=str(row.get("query") or "tekoäly"),
                limit=per_source_limit,
                max_pages=int(row.get("max_pages", 100)),
                already_collected=row.get("_already_collected") or (lambda _: False),
                pending=row.get("_pending_translations"),
            )
            return stamped_result(result)
        url = str(row.get("homepage") or row.get("url") or "").strip()
        if not url:
            raise SourceJobError("missing_web_url")
        if row.get("transcript"):
            # #450: a page that publishes its own transcript is a text source, not a
            # homepage to crawl. No audio or video is fetched -- the owner decision is
            # text-first -- and an absent transcript yields a warning, never a
            # synthesised stand-in.
            # #494: a show with a published transcript archive cannot be one row per episode, so a row
            # may name an index page instead of an episode. The discovery is bounded by the same
            # per-source limit as every other collector: a backfill must not flood a tick.
            index_limit = per_source_limit if row.get("transcript_index") else 0
            result = _call_with_retry(
                lambda: PodcastTranscriptCollector(url, index_limit=index_limit).collect(),
                policy=retry_policy or RetryPolicy(),
                is_retryable=lambda exc: _retryable_http_status(exc) in (429, 500, 502, 503, 504),
            )
            return stamped_result(result)
        fallback_feed = _WEB_SOURCE_FEED_FALLBACKS.get(url.rstrip("/"))
        if fallback_feed:
            result = RSSCollector([fallback_feed], max_items_per_feed=per_source_limit).collect()
            return stamped_result(result)
        parent = NormalizedRecord(
            document_id=url,
            platform="web",
            source_url=url,
            text="",
            raw_payload={},
            collection_provenance=CollectionProvenance(module="ai26-laskin-web-seed"),
        )

        # #321: a web_source is a homepage, so the stage has to discover what it
        # publishes before it can store anything the handoff will accept. Feeds first
        # (they carry dates and need no per-site knowledge, which is why the hardcoded
        # fallback map above was the wrong shape), then article links, whose pages
        # carry article:published_time for the existing fetcher to read. Only when
        # neither route yields a dated document does the old single-snapshot behaviour
        # remain, and that snapshot is still excluded downstream rather than guessed at.
        # #528: a source may declare that its publisher refuses a plain HTTP client. The profile is
        # read from the deployed row, never inferred from the URL, so no feed starts launching a
        # browser because someone guessed.
        profile = str(row.get("fetch_profile") or "http")
        page = fetch_html_page(url, fetch_profile=profile)
        if page is not None:
            final_url, html = page
            feed_urls = discover_feed_urls(html, final_url)[:3]
            if feed_urls:
                result = RSSCollector(feed_urls, max_items_per_feed=per_source_limit).collect()
                dated = [r for r in result.records if getattr(r.source, "created_at", None)]
                if dated:
                    return [
                        _stamp(r, row, collection_id=collection_id, worker_id=worker_id)
                        for r in dated
                    ], list(result.warnings)
            children: list[CanonicalRecord] = []
            for candidate in discover_article_urls(html, final_url, limit=per_source_limit):
                child = fetch_web_child(
                    candidate,
                    parent,
                    collection_id=collection_id,
                    arena=str(row.get("arena") or ""),
                    fetch_profile=profile,
                    text_only=True,
                )
                if child.record is not None and getattr(child.record.source, "created_at", None):
                    children.append(child.record)
            if children:
                return [
                    _stamp(r, row, collection_id=collection_id, worker_id=worker_id)
                    for r in children
                ], []

        outcome = fetch_web_child(
            url,
            parent,
            collection_id=collection_id,
            arena=str(row.get("arena") or ""),
            fetch_profile=profile,
            text_only=True,
        )
        if outcome.record is None:
            reason = _web_access_reason(outcome)
            if reason is not None:
                raise SourceJobError(reason, status_code=outcome.status_code)
            raise SourceJobError("web_fetch_failed", status_code=outcome.status_code)
        return [_stamp(outcome.record, row, collection_id=collection_id, worker_id=worker_id)], []

    if kind == "mastodon_account":
        acct = str(row.get("acct") or "").strip().removeprefix("@")
        if not re.fullmatch(r"[A-Za-z0-9_.-]+@[A-Za-z0-9.-]+(?::[0-9]+)?", acct):
            raise SourceJobError("invalid_mastodon_acct")
        _, host = acct.split("@", 1)
        result = _call_with_retry(
            lambda: MastodonCollector(
                f"https://{host}", acct=acct, limit=min(per_source_limit, 40)
            ).collect(),
            policy=retry_policy or RetryPolicy(),
            is_retryable=lambda exc: isinstance(exc, MastodonCollectionError) and exc.retryable,
        )
        return stamped_result(result)

    raise SourceJobError("unsupported_source_kind")


def _declared_budgets_bind(study_config: str | Path) -> bool:
    """Whether the study config declares its source caps as binding (#239.2).

    A `source_budgets` block whose caps exist but bind nothing is the least
    desirable state the issue names. The study declares the binding explicitly:

        source_budgets:
          enforce: true

    Absent or false keeps the previous opt-in behaviour, so an existing config is
    never silently changed into a capped run.
    """
    try:
        import yaml

        data = yaml.safe_load(Path(study_config).read_text(encoding="utf-8")) or {}
    except Exception:  # noqa: BLE001 - a missing config must not enable a cap
        return False
    budgets = data.get("source_budgets")
    if not isinstance(budgets, dict):
        return False
    return budgets.get("enforce") is True


def _rss_window(max_feeds: int, rss_limit: int, declared_depth: int = 5) -> tuple[int, int]:
    """How many feeds to poll and how deep, so the window fits the allocation (#293).

    The RSS stage fetched a window it could not store: with 8 feeds at 5 candidates against a
    20-record allocation, half of every cycle's fetch was discarded and a feed in the tail of the
    window collected nothing for hours. The budget has to size the window, not the other way
    round, so ``feeds * depth <= rss_limit`` holds by construction.

    The feed count shrinks to fit the declared depth; the depth is NOT shrunk to fit the feed
    count. Depth reduction looks free -- 8 feeds at 2 candidates fills 16 of 20 -- but it changes
    *which* records a cycle can store: only a feed's two newest items are ever fetched, so a feed
    publishing three items between two cycles silently loses the middle one forever, and the
    stored set stops being the prefix of an unbounded fetch that #301 pinned. Four feeds at the
    declared depth of five store the same 20 records the budget always stored, and the rotation
    gives the other 28 feeds their turn within a bounded number of cycles.

    Returns ``(feeds, depth)``.
    """
    if rss_limit <= 0:
        return (0, 0)
    depth = max(1, min(declared_depth, rss_limit))
    feeds = min(max(1, max_feeds), max(1, rss_limit // depth))
    return (feeds, depth)


def default_worker_id() -> str:
    """A worker id that names the machine, so the queue shows which host holds a lease.

    The old default was ``laskin-cron`` on every host, which made a WSL or desktop worker
    indistinguishable from Laskin in the shared queue.
    """
    explicit = os.environ.get("LACLAUGPT_WORKER_ID", "").strip()
    if explicit:
        return explicit
    host = (socket.gethostname() or "localhost").split(".")[0].lower()
    return f"{host}-cron"


def run_phase1_laskin(
    settings: Settings,
    *,
    study_config: str | Path,
    source_manifest: str | Path,
    collection_id: str | None = None,
    worker_id: str = "laskin-cron",  # callers pass a host-derived id; see default_worker_id
    max_feeds: int = 8,
    max_jobs: int = 6,
    per_source_limit: int = 5,
    limit: int = 40,
    rotation: int | None = None,
    tracked_plan: str | Path | None = None,
    bridge_targets: str | Path | None = None,
    enforce_source_budgets: bool | None = None,
    dispatch: Any | None = None,
    dispatch_lease_seconds: int = 1800,
    capabilities: Any = None,
    codebook: str | Path | None = None,
) -> dict[str, Any]:
    routed = collection_id or settings.project_id
    if routed != settings.project_id:
        raise ValueError("Laskin must use the configured project_id as collection_id")
    if rotation is None:
        rotation = int(time.time() // 3600)

    scope = load_scope(codebook) if codebook else None
    all_jobs = load_non_browser_jobs(source_manifest)
    if scope is not None:
        all_jobs, paused_jobs = partition_rows(all_jobs, scope)
    else:
        paused_jobs = []
    setup_errors = preflight_optional_dependencies(all_jobs)
    if setup_errors:
        return {
            "status": "setup_error",
            "project_id": settings.project_id,
            "collection_id": routed,
            "worker_id": worker_id,
            "browser_sources_started": 0,
            "rss_records_synced": 0,
            "non_browser_jobs_considered": 0,
            "non_browser_records_collected": 0,
            "non_browser_records_synced": 0,
            "records_synced": 0,
            "records_new": 0,
            "records_updated": 0,
            "skipped_before_publication_floor": 0,
            "warnings": [],
            "errors": setup_errors,
            "setup_errors": setup_errors,
            "notification_errors": [],
            "source_outcomes": [],
            "manifest_drift": None,
            "source_budget": None,
            "deferred_by_source_budget": 0,
        }

    # Reserve a bounded share for non-browser jobs before RSS re-syncs can exhaust
    # the common write limit. This changes allocation, not the total tick cap.
    # No reservation is needed when the manifest has no eligible jobs.
    non_browser_reserve = min(limit // 2, max_jobs * per_source_limit) if all_jobs else 0
    rss_limit = limit - non_browser_reserve
    # Never fetch more feed candidates than can be persisted in this tick (#293).
    # Preserve the total tick cap and the non-browser reservation.
    # The RSS depth stays the declared five. It is budget-shaped, not the platform
    # polling window (#441), so raising per_source_limit must not collapse the feed
    # rotation to one feed per tick -- the starvation #293 fixed.
    rss_feeds, rss_feed_depth = _rss_window(max_feeds, rss_limit)
    rss = run_phase1_rss(
        settings,
        study_config=study_config,
        source_manifest=source_manifest,
        collection_id=routed,
        worker_id=worker_id,
        max_feeds=rss_feeds,
        per_feed_limit=rss_feed_depth,
        limit=rss_limit,
        rotation=rotation * rss_feeds,
        codebook_scope=scope,
    )
    remaining = max(limit - int(rss.get("records_synced", 0)), 0)
    created = int(rss.get("records_new", 0))
    deferred_by_budget = 0
    sink = DistributedCaptureSink(settings)
    sink.assert_private_config(study_config)
    retry_policy = load_collector_retry_policy(study_config)

    # Issue #215: the study DECLARES per-source daily caps in `source_budgets`, but
    # nothing enforced them, so a prolific source's records accumulated unchecked.
    # Opt-in, because enabling a cap changes what the corpus contains -- a sampling
    # decision. The day's count comes from the store, since one hourly cycle is one
    # process and a memory counter would reset every tick.
    # Issue #239.2: the study DECLARES the caps; a declaration in the audited
    # config should bind the pipeline it governs, rather than depending on a
    # wrapper flag nobody passes. `enforce_source_budgets` stays as an explicit
    # override: True forces the declared caps on, False forces them off (for a
    # deliberate unbounded run), None -- the default -- follows the study config.
    if enforce_source_budgets is None:
        enforce_source_budgets = _declared_budgets_bind(study_config)
    budget = None
    if enforce_source_budgets:
        from .source_budget import SourceDailyBudget, load_source_caps, utc_day

        identities = [str(row.get("name") or "") for row in all_jobs if row.get("name")]
        # Map each configured source to its platform, so only account-shaped
        # sources receive a per-source cap.
        source_platform = {
            str(row.get("name")): str(row.get("kind") or "").replace("_account", "")
            for row in all_jobs
            if row.get("name")
        }
        caps = load_source_caps(study_config, identities, platforms=source_platform)
        if caps:
            since = f"{utc_day()}T00:00:00+00:00"
            budget = SourceDailyBudget(
                caps=caps,
                count_today=lambda name, _day: sink.records.count_by_source_since(
                    name, since_iso=since, collection_id=routed
                ),
            )
    policy = RealtimePolicy.ai26()
    if dispatch is not None:
        # #378: the queue decides, not the local manifest window. Fallback to the
        # manifest slice stays available by simply not passing a dispatcher.
        jobs = dispatch_claim(
            dispatch,
            all_jobs,
            worker_id=worker_id,
            max_jobs=max_jobs,
            lease_seconds=dispatch_lease_seconds,
            capabilities=capabilities or LASKIN_CAPABILITIES,
            # The runner executes non-browser kinds only. Claiming a browser kind here would park it
            # on a lease until it expired, which is worse than leaving it for the capture path.
            executable_kinds=NON_BROWSER_KINDS,
        )
    else:
        jobs = select_job_window(all_jobs, max_jobs=max_jobs, rotation=rotation * max_jobs)
    synced = 0
    undetermined_non_browser = 0
    collected = 0
    skipped_before_floor = 0
    warnings = list(rss.get("warnings") or [])
    errors = list(rss.get("errors") or [])
    # #406: what the worker *could* still claim after this cycle's claim. Without it, eleven
    # sources that had never been claimed looked exactly like an idle queue, and fourteen cycles
    # in a row reported `ok` with `deferred_by_tick_limit: 0` while a whole stratum was frozen.
    claimable_by_kind: dict[str, int] = {}
    if dispatch is not None:
        probe_claimable = getattr(dispatch, "claimable_by_kind", None)
        if callable(probe_claimable):
            try:
                claimable_by_kind = probe_claimable(
                    capabilities or LASKIN_CAPABILITIES, kinds=NON_BROWSER_KINDS
                )
            except Exception as exc:  # noqa: BLE001 - a counter must not fail the cycle
                warnings.append(f"claimable_by_kind unavailable: {str(exc)[:120]}")
    claimable_not_claimed = int(sum(claimable_by_kind.values()))
    source_outcomes: list[dict[str, Any]] = []
    deferred_by_tick_limit = 0

    for row in jobs:
        outcome: dict[str, Any] = {
            "kind": str(row.get("kind") or ""),
            "name": str(row.get("name") or "unnamed"),
            "priority": str(row.get("priority") or "P2"),
            "status": "deferred",
            "reason": "tick_record_limit",
            "records_collected": 0,
            "records_synced": 0,
            "skipped_before_publication_floor": 0,
        }
        source_outcomes.append(outcome)
        if synced >= remaining:
            deferred_by_tick_limit += 1
            # A job we claimed but cannot run this tick goes straight back to the
            # queue, otherwise its lease would hold it until it expired.
            dispatch_finish(dispatch, row, outcome, worker_id=worker_id)
            continue
        try:
            if row.get("collector") == "eduskunta":
                row = {
                    **row,
                    "_already_collected": lambda record: sink.records.eduskunta_revision_collected(
                        record, collection_id=routed
                    ),
                    "_pending_translations": sink.records.pending_eduskunta_translations(
                        collection_id=routed, limit=max(1, per_source_limit // 2)
                    ),
                }
            records, source_warnings = _records_for_job(
                row,
                collection_id=routed,
                worker_id=worker_id,
                per_source_limit=per_source_limit,
                retry_policy=retry_policy,
            )
            # #295: warn by source when publication timestamps cannot be parsed.
            unparsed_time_warning = unparsed_source_time_warning(records)
            if unparsed_time_warning:
                source_warnings = [*source_warnings, unparsed_time_warning]
            warnings.extend(source_warnings)
            # #294: a missing language tag is a metadata-quality report, not a
            # source-health failure, so it goes into the cycle warnings without
            # changing this job's outcome status.
            language_warning = unlabelled_language_warning(records)
            if language_warning:
                warnings.append(language_warning)
            collected += len(records)
            outcome.update(
                status="warning" if source_warnings else "ok",
                reason="collector_warnings" if source_warnings else "",
                records_collected=len(records),
            )
            for record in records:
                published = parse_source_time(record.source.created_at)
                if (
                    policy.publication_date_floor
                    and published
                    and published < policy.publication_date_floor
                ):
                    skipped_before_floor += 1
                    outcome["skipped_before_publication_floor"] += 1
                    continue
                if synced >= remaining:
                    break
                if record.provenance:
                    provenance = record.provenance[-1]
                    provenance.metadata["caller"] = settings.caller
                    provenance.metadata["execution"] = settings.execution
                    if settings.run_id and not provenance.run_id:
                        provenance.run_id = settings.run_id
                payload = record.model_dump(mode="json")
                payload["collection_id"] = routed
                arena = str(record.source.raw_metadata.get("arena") or "")
                if arena:
                    payload["arena"] = arena
                if budget is not None and not budget.admit(payload):
                    deferred_by_budget += 1
                    continue
                _, record_created = sink.ingest_with_status(payload)
                synced += 1
                if record.source.raw_metadata.get("language_status") == "undetermined":
                    undetermined_non_browser += 1
                outcome["records_synced"] += 1
                if record_created:
                    created += 1
        except SourceJobError as exc:
            access_constrained = row.get("kind") == "web_source" and exc.reason in {
                "http_401",
                "http_403",
                "tls_self_signed",
                "tls_certificate_invalid",
                "browser_refused",
            }
            outcome.update(
                status="blocked"
                if access_constrained or exc.status_code in (401, 403)
                else "error",
                reason=exc.reason,
                http_status=exc.status_code,
            )
            if access_constrained:
                outcome["access_constrained"] = True
            else:
                errors.append(f"{row.get('kind')}:{row.get('name', 'unnamed')}: {exc.reason}")
        except HollowRecordError as exc:
            # #322: the sink refused a capture that would have carried no text, no raw
            # payload/ref and no media. Report the refusal against the configured source
            # and URL, so a hollow capture is a visible source error rather than a silent
            # skip -- and rather than a success it cannot back up.
            outcome.update(status="error", reason=exc.reason)
            errors.append(
                f"{row.get('kind')}:{row.get('name', 'unnamed')}: {exc.reason}: {exc.source_url}"
            )
        except Exception as exc:  # noqa: BLE001
            # A full object store or an unreachable database is an outage, not a bad
            # source. Naming it separately keeps the retry budget intact and stops an
            # infrastructure problem from being reported as a collector failure.
            message = str(exc)
            infra = any(
                marker in message
                for marker in (
                    "QuotaExceeded",
                    "ObjectStoreError",
                    "ServerSelectionTimeoutError",
                    "AutoReconnect",
                    "connection refused",
                    "Connection refused",
                )
            )
            outcome.update(
                status="error",
                reason="object_store_or_database_unavailable"
                if infra
                else "collection_or_ingest_failed",
            )
            if infra:
                outcome["infrastructure"] = True
            errors.append(f"{row.get('kind')}:{row.get('name', 'unnamed')}: {message[:180]}")
        dispatch_finish(dispatch, row, outcome, worker_id=worker_id)

    # Issue #206: make source-manifest drift visible every cycle. The deployed
    # manifest is gitignored runtime config; the audited plan lives in
    # configs/studies/. When the plan gains a source, nothing used to say the
    # running set was behind it. `tracked_plan` is opt-in so the runner never
    # guesses a repository path, and the comparison is read-only.
    manifest_drift: dict[str, Any] | None = None
    if tracked_plan is not None:
        try:
            from .manifest_drift import (
                baseline_provenance,
                compare_bridge_targets,
                compare_manifests,
                drift_summary,
            )

            drift_report = compare_manifests(source_manifest, tracked_plan)
            baseline = baseline_provenance(tracked_plan)
            if bridge_targets is not None:
                bridge_report = compare_bridge_targets(
                    source_manifest, tracked_plan, bridge_targets
                )
                drift_report["x_bridge"] = bridge_report
                drift_report["in_sync"] = drift_report["in_sync"] and bridge_report["in_sync"]
            manifest_drift = {
                "in_sync": drift_report["in_sync"],
                "summary": drift_summary(drift_report),
                "added": drift_report["added"],
                "removed": drift_report["removed"],
                "deployed_total": drift_report["deployed_total"],
                "tracked_total": drift_report["tracked_total"],
                # A drift report is only as good as the baseline it compared against; when that
                # baseline comes from a stale or untracked checkout the drift describes the checkout,
                # not the audited plan (#699).
                "baseline": baseline,
                "x_bridge": drift_report.get("x_bridge", {"checked": False}),
            }
        except Exception as exc:  # noqa: BLE001 - a report must not fail the cycle
            manifest_drift = {"in_sync": None, "error": str(exc)[:180]}

    # Count actual successfully stored records, rather than warning strings that
    # may include records rejected by date floors or sampling budgets.
    tick_budget = {
        "limit": limit,
        # #441: the per-source sampling window is a decision, so each cycle records the value it
        # actually used. A clipped burst is then visible in the log as a window, not as a mystery.
        "per_source_limit": per_source_limit,
        "rss_allocation": rss_limit,
        # #458: this is a RECORD budget, never a job count. A worker claiming
        # six jobs can fill it after four five-record sources; this is not idle capacity.
        "budget_unit": "records",
        "non_browser_reserved": non_browser_reserve,
        "non_browser_full_source_windows": non_browser_reserve // per_source_limit,
        "rss_synced": int(rss.get("records_synced", 0)),
        "non_browser_synced": synced,
        "non_browser_records_remaining": max(remaining - synced, 0),
        "unused": max(limit - int(rss.get("records_synced", 0)) - synced, 0),
        "unused_unit": "records",
        "jobs_admitted": [o["name"] for o in source_outcomes if o["reason"] != "tick_record_limit"],
        "jobs_deferred": [o["name"] for o in source_outcomes if o["reason"] == "tick_record_limit"],
        "deferred_jobs_tick_limit": deferred_by_tick_limit,
        "jobs_claimed": len(jobs),
        "claimable_jobs_after_claim": claimable_not_claimed,
        # The dispatcher owns lease scheduling; its claimable count is not a
        # deterministic round-robin position and cannot yield an honest ETA.
        "next_claim_eta_cycles": None
        if dispatch is not None
        else ((len(all_jobs) + max_jobs - 1) // max_jobs if all_jobs else 0),
        "rotation": rotation,
        # #293: what the RSS window actually was and which feeds it polled. The
        # rotation is a position in the priority-ordered manifest; the window is
        # `window_size` feeds and advances by the same amount each cycle, so a
        # full pass takes `cycles_per_pass` cycles. Logged so per-feed cadence is
        # verifiable from the cycle log instead of inferred from timestamps.
        "rss_feed_window": {
            "rotation": int(rss.get("feed_window_rotation", 0) or 0),
            "window_size": rss_feeds,
            "window": list(rss.get("feed_names") or []),
            "polled": list(rss.get("feeds_polled_names") or []),
            "feeds_in_manifest": int(rss.get("feeds_in_manifest", 0) or 0),
            "cycles_per_pass": (
                -(-int(rss.get("feeds_in_manifest", 0) or 0) // rss_feeds) if rss_feeds else 0
            ),
        },
        "source_budget_deferrals_are_separate": True,
    }
    return {
        "status": "partial"
        if errors or any(o.get("access_constrained") for o in source_outcomes)
        else "ok",
        "codebook_scope": scope_summary(scope, active=len(all_jobs), paused=len(paused_jobs)),
        "project_id": settings.project_id,
        "collection_id": routed,
        "worker_id": worker_id,
        "browser_sources_started": 0,
        "rss_records_synced": int(rss.get("records_synced", 0)),
        "non_browser_jobs_considered": len(jobs),
        # #406: claimable jobs this cycle did not claim, by kind. A starved stratum shows up here
        # instead of hiding behind `status: ok`.
        "claimable_not_claimed": claimable_not_claimed,
        # The name this metric was proposed under in #406; kept so the issue text and the cycle
        # record agree, and so a dashboard written against either spelling works.
        "claimable_but_unclaimed": claimable_not_claimed,
        "claimable_by_kind": dict(sorted(claimable_by_kind.items())),
        "non_browser_records_collected": collected,
        "non_browser_records_synced": synced,
        # Issue #396: records stored while their raw object could not be uploaded. Non-zero
        # means the corpus is intact but the object store is refusing writes.
        "raw_objects_pending": int(getattr(sink, "pending_raw_uploads", 0)),
        "records_synced": int(rss.get("records_synced", 0)) + synced,
        "records_new": created,
        "records_updated": (int(rss.get("records_synced", 0)) + synced) - created,
        "skipped_before_publication_floor": int(rss.get("skipped_before_publication_floor", 0))
        + skipped_before_floor,
        "warnings": warnings,
        "errors": errors,
        "source_outcomes": source_outcomes,
        "tick_budget": tick_budget,
        "deferred_by_tick_limit": deferred_by_tick_limit,
        "source_budget": (budget.summary() if budget is not None else None),
        "deferred_by_source_budget": deferred_by_budget,
        "manifest_drift": manifest_drift,
        # #457: parsed defensively -- a malformed verdict must not cost the cycle its summary.
        "runtime_drift": runtime_drift_verdict(),
        "capture_freshness": runtime_drift_verdict(key="LACLAUGPT_AI26_CAPTURE_FRESHNESS_JSON"),
        "language_undetermined_stored": int(rss.get("language_undetermined_stored", 0))
        + undetermined_non_browser,
        "notification_errors": list(rss.get("notification_errors") or [])
        + list(sink.notification_errors),
    }


def runtime_drift_verdict(
    environment: dict[str, str] | None = None, *, key: str = "LACLAUGPT_AI26_RUNTIME_VERDICT_JSON"
) -> dict[str, object] | None:
    """Parse the wrapper's runtime verdict without letting bad JSON cost the cycle its summary.

    #457 puts the drift verdict in the cycle summary, which means the summary now depends on
    an environment string written by a shell script. `json.loads` inline would raise there,
    and a cycle that *did* collect would lose its whole summary -- turning a bad log line into
    missing evidence. Unparseable input is recorded as exactly that, and an absent verdict
    stays `None` rather than being dressed up as "in sync".
    """
    raw = (environment if environment is not None else os.environ).get(key, "")
    if not str(raw).strip():
        return None
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return {"verdict": "unparseable"}
    return parsed if isinstance(parsed, dict) else {"verdict": "unparseable"}


def per_source_limit_default(environment: dict[str, str] | None = None) -> int:
    """How many newest items one platform poll asks for (#441).

    This is a sampling window, not a feed property: the collector returns the newest N, so a burst that
    lands between two polls is clipped exactly at N. Five was neither the feed nor the study intent — a
    1-2 h interval on a busy account carried 7-16 posts, and the 75-100/day per-source caps imply 15-20
    polls/day. The default therefore covers a burst while keeping four polls inside the daily cap, and the
    environment variable exists so a study can widen it without a code change.

    Bounded on purpose: a runaway value turns one poll into a full timeline download, which is a different
    (and much more expensive) collection decision.
    """
    raw = (environment if environment is not None else os.environ).get(
        "LACLAUGPT_AI26_PER_SOURCE_LIMIT", ""
    )
    try:
        value = int(raw) if str(raw).strip() else 25
    except ValueError:
        value = 25
    if value < 1:
        # A zero or negative window would silently poll one item; that is a broken configuration,
        # not a decision, so it falls back to the documented default instead of clamping to 1.
        value = 25
    return min(value, 200)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="laclaugpt-ai26-laskin")
    parser.add_argument("--study-config", required=True)
    parser.add_argument("--source-manifest", required=True)
    parser.add_argument("--collection-id", default=None)
    parser.add_argument("--worker-id", default=default_worker_id())
    parser.add_argument("--max-feeds", type=int, default=8)

    parser.add_argument("--max-jobs", type=int, default=6)
    parser.add_argument("--per-source-limit", type=int, default=per_source_limit_default())
    parser.add_argument("--limit", type=int, default=40)
    # Three-state deliberately: `store_true` would make an ABSENT flag pass
    # False and thereby force the caps OFF, silently overriding a study that
    # declares `source_budgets.enforce: true` (#239.2). Default None = follow the
    # study config; the explicit flag forces on, --no-... forces off.
    parser.add_argument(
        "--enforce-source-budgets",
        dest="enforce_source_budgets",
        action="store_true",
        default=None,
        help="force the study's declared per-source daily caps ON (#215); default follows the study config",
    )
    parser.add_argument(
        "--no-enforce-source-budgets",
        dest="enforce_source_budgets",
        action="store_false",
        help="force the declared caps OFF for a deliberate unbounded run",
    )
    parser.add_argument(
        "--bridge-targets",
        default=None,
        help="private JSON array of X handles used by the external bridge; audit only",
    )
    parser.add_argument(
        "--tracked-plan",
        default=None,
        help="audited plan under configs/studies/; when set, report manifest drift",
    )
    parser.add_argument(
        "--dispatch-mongo",
        action="store_true",
        help="claim work from the shared MongoDB job queue instead of slicing the local manifest (#378)",
    )
    parser.add_argument(
        "--capabilities",
        default=os.environ.get("LACLAUGPT_WORKER_CAPABILITIES", "laskin"),
        choices=("laskin", "non_browser", "localhost", "all"),
        help=(
            "declare this worker's capabilities for the shared queue (#378): 'laskin'/'non_browser' "
            "never see browser kinds; 'localhost'/'all' declare a browser-capable host. The runner "
            "still claims only kinds it can execute, so a browser kind is never parked on a lease."
        ),
    )
    parser.add_argument(
        "--dispatch-lease-seconds",
        type=int,
        default=1800,
        help="lease length for claimed jobs; must exceed one collection cycle",
    )
    parser.add_argument(
        "--codebook",
        default=os.environ.get("LACLAUGPT_CODEBOOK"),
        help=(
            "shared codebook YAML (#222). Its scope.arenas decides which sources run; "
            "out-of-scope sources are paused, never deleted"
        ),
    )
    args = parser.parse_args(argv)

    settings = Settings()
    dispatch = None
    if args.dispatch_mongo:
        from pymongo import MongoClient

        from .distributed import ProjectNamespace
        from .distributed_jobs import JobLeaseStore

        if not settings.mongodb_uri:
            parser.error("--dispatch-mongo needs a MongoDB URI in the settings")
        client = MongoClient(
            settings.mongodb_uri,
            serverSelectionTimeoutMS=settings.mongodb_connect_timeout_ms,
            connect=False,
        )
        collection = client[settings.mongodb_database][
            ProjectNamespace(project_id=settings.project_id).mongo_collection("jobs")
        ]
        dispatch = JobLeaseStore(collection)
        dispatch.ensure_indexes()

    try:
        result = run_phase1_laskin(
            settings,
            study_config=args.study_config,
            source_manifest=args.source_manifest,
            collection_id=args.collection_id,
            worker_id=args.worker_id,
            max_feeds=args.max_feeds,
            max_jobs=args.max_jobs,
            per_source_limit=args.per_source_limit,
            limit=args.limit,
            tracked_plan=args.tracked_plan,
            bridge_targets=args.bridge_targets,
            enforce_source_budgets=args.enforce_source_budgets,
            dispatch=dispatch,
            dispatch_lease_seconds=args.dispatch_lease_seconds,
            capabilities=(
                LOCALHOST_CAPABILITIES
                if args.capabilities in {"localhost", "all"}
                else LASKIN_CAPABILITIES
            ),
            codebook=args.codebook,
        )
    except STORE_UNAVAILABLE_ERRORS as exc:
        # A store outage should degrade the pipeline and say so, not vanish into a
        # traceback: when MongoDB was unreachable for four days in November 2026 the
        # cron log carried a stack trace per tick and nothing that stated how many
        # observation windows were lost (#440). The declaration below is that
        # statement, and the non-zero exit keeps the failure visible.
        result = {
            "status": "store_unavailable",
            "collection_id": args.collection_id or settings.project_id,
            "worker_id": args.worker_id,
            "records_synced": 0,
            "records_new": 0,
            "errors": [f"{type(exc).__name__}: {exc}"],
            "windows_missed": 1,
            "missed_windows_recoverable": False,
            "declaration": (
                "this tick captured nothing: the canonical record store was unreachable. "
                "Window-driven sources (RSS, scholarly, web) can be partly backfilled from "
                "their own published windows; social timelines (bluesky, mastodon) scroll "
                "out of the collector's reach and this window is lost."
            ),
        }
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return 3

    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0 if not result["errors"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
