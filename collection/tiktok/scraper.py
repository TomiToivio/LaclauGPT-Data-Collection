"""Turn the existing TikTok parser's output into frozen-schema records (#581).

The parsing itself is not rewritten: ``collectors/platforms/tiktok.py`` already reads the embedded
page data (including the profile ``itemList`` that cost a bug in #568). This module only decides what a
TikTok item means in terms of the sixteen fields — which is the one thing the schema owns.

Every platform-specific fact goes into ``source_json``: metrics, hashtags, music, the discovery
surface the post was found on, and the capture timestamp. Nothing is promoted to the root, because a
second collector must be able to write the same shape without arguing about whose fields win.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Any
from collections.abc import Iterable, Mapping

from laclaugpt_data_collection.collectors.platforms import tiktok as tiktok_parser

from .schema import SchemaViolation, build, canonical_id

SOURCE_TYPE = "tiktok"
CANONICAL_PREFIX = "https://www.tiktok.com/"


def canonical_url(item: Mapping[str, Any]) -> str:
    """``/@handle/video/<id>`` — stable across the surfaces the item can be discovered on."""
    author = (item.get("author") or {}).get("uniqueId") or ""
    video_id = str(item.get("id") or "")
    if not author or not video_id:
        raise SchemaViolation(
            "a TikTok item without an author handle or video id has no canonical URL"
        )
    return f"{CANONICAL_PREFIX}@{author}/video/{video_id}"


def published(item: Mapping[str, Any]) -> str | None:
    """TikTok gives epoch seconds. Absent means absent — never "now"."""
    raw = item.get("createTime")
    try:
        seconds = int(raw)
    except (TypeError, ValueError):
        return None
    if seconds <= 0:
        return None
    return datetime.fromtimestamp(seconds, tz=UTC).isoformat()


def media_url(item: Mapping[str, Any]) -> str | None:
    """The signed download address, which is why the download starts immediately."""
    video = item.get("video") or {}
    for key in ("downloadAddr", "playAddr"):
        value = video.get(key)
        if isinstance(value, str) and value:
            return value
    return None


def record_from_item(
    item: Mapping[str, Any],
    *,
    project: str,
    reason: str,
    discovery: str,
    captured_at: str | None = None,
) -> dict[str, Any]:
    """One TikTok item as one frozen-schema record."""
    url = canonical_url(item)
    stats = item.get("stats") or {}
    video = item.get("video") or {}
    author = item.get("author") or {}
    payload = {
        "capture": {
            "surface": discovery,
            "captured_at": captured_at,
            "parser": "tiktok.capture",
        },
        "author": {
            "handle": author.get("uniqueId"),
            "nickname": author.get("nickname"),
            "verified": author.get("verified"),
        },
        "metrics": {
            "play_count": stats.get("playCount"),
            "digg_count": stats.get("diggCount"),
            "comment_count": stats.get("commentCount"),
            "share_count": stats.get("shareCount"),
        },
        "video": {
            "duration_seconds": video.get("duration"),
            "width": video.get("width"),
            "height": video.get("height"),
        },
        "hashtags": [
            tag.get("hashtagName")
            for tag in ((item.get("challenges") or item.get("textExtra")) or [])
            if isinstance(tag, Mapping) and tag.get("hashtagName")
        ],
        "music": (item.get("music") or {}).get("title"),
        "collection_id": item.get("collection_id"),
        "raw_item_sha256": hashlib.sha256(
            repr(sorted(item.items())).encode("utf-8", "replace")
        ).hexdigest(),
    }
    return build(
        source_url=url,
        source_id=str(item.get("id") or canonical_id(url)),
        source_text=item.get("desc"),
        source_type=SOURCE_TYPE,
        source_title=None,
        source_author=author.get("uniqueId"),
        source_published=published(item),
        source_file=media_url(item),
        source_json=payload,
        source_project=[project],
        source_reason=reason,
        now=datetime.now(tz=UTC),
    )


def records_from_capture(
    response: Any,
    *,
    surface_url: str,
    project: str,
    reason: str,
    captured_at: str | None = None,
    limit: int = 50,
    request_url: str | None = None,
) -> list[dict[str, Any]]:
    """Parse one captured page (or API payload) into records, bounded by ``limit``.

    ``limit`` is the pilot cap: a page that embeds forty videos must not silently become a
    forty-video collection when the issue asked for ten.
    """
    if limit < 1:
        raise ValueError("limit must be at least 1")
    items: Iterable[Mapping[str, Any]] = tiktok_parser.capture(
        response, CANONICAL_PREFIX, request_url or surface_url
    )
    records, seen = [], set()
    for item in items:
        if len(records) >= limit:
            break
        try:
            record = record_from_item(
                item, project=project, reason=reason, discovery=surface_url, captured_at=captured_at
            )
        except SchemaViolation:
            # An item that cannot be given a canonical identity is not a record; the next one may be.
            continue
        if record["source_url"] in seen:
            continue
        seen.add(record["source_url"])
        records.append(record)
    return records
