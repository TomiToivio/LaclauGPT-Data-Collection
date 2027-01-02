"""Fetch RSS/Atom entries and preserve source text and sampling provenance."""
from __future__ import annotations

import hashlib
from typing import Any
from urllib.request import BaseHandler, Request

import httpx

from ..models import CollectionProvenance, NormalizedRecord
from .base import CollectionResult


def _safe_str(obj: Any, attr: str) -> str:
    """Return ``obj.attr`` as string, defaulting to empty string."""
    return str(getattr(obj, attr, "") or "")


class _FeedTimeout(BaseHandler):
    """Apply a socket timeout to each request made by feedparser's own opener."""

    def http_request(self, request: Request) -> Request:
        request.timeout = 20
        return request

    https_request = http_request


def parse_configured_feed(url: str) -> Any:
    import feedparser

    parsed = feedparser.parse(url, handlers=[_FeedTimeout()])
    # feedparser returns some transport errors in its parse result.
    error = getattr(parsed, "bozo_exception", None)
    if isinstance(error, OSError):
        raise error
    return parsed


class RSSCollector:
    def __init__(
        self,
        feed_urls: list[str],
        *,
        max_items_per_feed: int = 100,
        source_name: str = "",
        safe_agent_feed: bool = False,
    ) -> None:
        self.feed_urls = feed_urls
        self.max_items_per_feed = max_items_per_feed
        # Optional human label for the configured source. Warnings from the
        # collection runner are aggregated anonymously, so without this a
        # zero-item feed is indistinguishable from any other source.
        self.source_name = source_name
        self.safe_agent_feed = safe_agent_feed

    def collect(self) -> CollectionResult:
        """Fetch bounded feed entries; record transport and parsing warnings separately."""
        try:
            import feedparser
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise RuntimeError("Install laclaugpt-data-collection[feeds] for RSS/Atom support") from exc

        result = CollectionResult()
        label = f"{self.source_name}: " if self.source_name else ""
        for feed_url in self.feed_urls:
            result.requests_seen += 1
            try:
                if self.safe_agent_feed:
                    from ..integrations.agent_feed import fetch_feed_bytes

                    parsed = feedparser.parse(fetch_feed_bytes(feed_url))
                else:
                    parsed = parse_configured_feed(feed_url)
            except (OSError, ValueError, httpx.HTTPError) as exc:
                result.warnings.append(f"{label}feed transport failure ({type(exc).__name__})")
                continue
            status = getattr(parsed, "status", None)
            if isinstance(status, int) and status >= 400:
                result.warnings.append(f"{label}feed HTTP failure ({status})")
                continue
            entries = list(parsed.entries[: self.max_items_per_feed])
            if getattr(parsed, "bozo", False):
                error = type(getattr(parsed, "bozo_exception", None)).__name__
                result.warnings.append(f"{label}feed parsing warning ({error})")
            result.bodies_seen += 1
            result.raw_items_seen += len(entries)
            for entry in entries:
                record = _entry_to_record(feed_url, entry, feed_language=_feed_language(parsed))
                if record:
                    result.records.append(record)
        if not result.records and not result.warnings:
            if result.bodies_seen and not result.raw_items_seen:
                # Parsed cleanly and carried nothing: a publisher-side empty
                # feed, not payload drift. Report it by name so the source is
                # identifiable in the aggregated cycle warnings.
                result.warnings.append(result.empty_feed_warning(self.source_name))
            else:
                result.warnings.append(result.zero_result_warning or "No feed items collected")
        return result


def _feed_language(parsed: Any) -> str:
    """The feed-level declared language, or "" when the parser does not report one.

    `feedparser` returns a dict-like `parsed.feed`, but a parser stub (and an Atom
    document with no feed-level language) may carry no `feed` at all, or carry it as
    a plain object rather than a mapping. Reading the attribute unconditionally made
    every such parse raise AttributeError, which the plugin layer surfaced as a
    whole-source collection failure -- so a missing *optional* language field took
    down feeds that had parsed perfectly well.

    A declared language is a hint; its absence is not an error. The per-entry
    language is resolved later by `resolve_language`, which falls back to content
    detection, so nothing is lost by returning "" here.
    """
    feed = getattr(parsed, "feed", None)
    if isinstance(feed, dict):
        return str(feed.get("language", "") or "")
    language = getattr(feed, "language", "")
    return str(language or "")


def _entry_to_record(feed_url: str, entry: Any, *, feed_language: str = "") -> NormalizedRecord | None:
    """Map one nonempty entry without guessing missing publication times or full text."""
    link = _safe_str(entry, "link")
    title = _safe_str(entry, "title")
    summary = _safe_str(entry, "summary")
    # Preserve a genuinely missing publication time as missing. Collection time
    # must never masquerade as source publication time in realtime scheduling.
    published = str(getattr(entry, "published", "") or getattr(entry, "updated", "") or "")
    source_id = str(getattr(entry, "id", "") or link or f"{title}|{published}")
    document_id = hashlib.sha256(source_id.encode("utf-8")).hexdigest()
    if not (link or title or summary):
        return None
    author = _safe_str(entry, "author")
    raw_entry = dict(entry) if hasattr(entry, "items") else {"value": str(entry)}
    # #296: an aggregator item (Google News and friends) carries the publisher in
    # the entry's `source` element, and its own link is the aggregator's opaque
    # token -- not the article. Record the publisher here, where the data is; the
    # row-level declaration in the manifest says the feed is an aggregator.
    syndication = getattr(entry, "source", None)
    publisher_url = publisher_name = ""
    if hasattr(syndication, "get"):
        publisher_url = str(syndication.get("href") or "")
        publisher_name = str(syndication.get("title") or "")
    from ..language import resolve_language

    # Prefer full publisher-provided article content to a short RSS excerpt
    # when detecting language. Preserve source declarations and stored text.
    parts = getattr(entry, "content", None) or []
    full_text = "\n\n".join(
        str(part.get("value") or "") for part in parts if hasattr(part, "get")
    )
    excerpt = "\n\n".join(part for part in (title, summary) if part)
    language, language_method = resolve_language(
        max((excerpt, full_text), key=len),
        declared=str(getattr(entry, "language", "") or feed_language),
    )
    # #450: a short RSS summary is not a complete article. When the entry carries the publisher's own
    # full content, store it; otherwise store the excerpt and say so, so nothing downstream can treat an
    # excerpt as full text.
    body = full_text if len(full_text.strip()) > len(excerpt.strip()) else excerpt
    completeness = "full_text" if body is full_text and full_text.strip() else "feed_excerpt"
    metadata: dict[str, Any] = {
        "source_publication_time_present": bool(published),
        "language_method": language_method,
        "text_completeness": completeness,
        "text_source": "feed_entry_content" if completeness == "full_text" else "feed_entry_summary",
        "text_chars": len(body),
    }
    if publisher_url or publisher_name:
        metadata["publisher_url"] = publisher_url
        metadata["publisher_name"] = publisher_name
    return NormalizedRecord(
        document_id=document_id,
        platform="rss",
        # #779: the route is observed here (feed parser), never guessed.
        collection_method="rss",
        author=author,
        language=language,
        timestamp=published,
        source_url=link,
        text=body,
        raw_payload=raw_entry,
        raw_content_type="application/feed+json",
        collection_provenance=CollectionProvenance(
            module="rss-feedparser",
            visited_url=feed_url,
            api_url=link,
            transformations=["rss-atom-parse", "map-entry"],
            metadata=metadata,
        ),
    )
