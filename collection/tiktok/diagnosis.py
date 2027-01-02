"""Why a capture produced no records.

A profile page that yields nothing has three very different meanings, and confusing them cost a night:

* **`session_required`** — TikTok served the logged-out shell. The account metadata is there (`webapp.user-detail`
  present, `videoCount` a number) but `itemList` is empty and the DOM carries no `/video/` links. Scraping harder
  cannot fix this; a logged-in Firefox session can.
* **`empty_account`** — the same shape but `videoCount` is 0, so there is genuinely nothing to collect and the
  account is simply not a pilot target.
* **`unrecognised`** — no content scope at all: a challenge page, an error, a payload shape this parser does not
  know. It must not be mistaken for either of the above.

The distinction is recorded in `source_json.capture_diagnosis` on records and reported as `reason` in the ingest
summary, so a run that collected nothing says *why* in one word.
"""

from __future__ import annotations

import json
import re
from typing import Any

#: Scopes that carry post lists. `webapp.user-detail` holds a profile's items; the others appear on tag/search and
#: on the video page. Their absence means the page is not a content page at all.
CONTENT_SCOPES = (
    "webapp.user-detail",
    "webapp.video-detail",
    "webapp.tag-detail",
    "webapp.search-detail",
    "webapp.post-detail",
)

VIDEO_LINK = re.compile(r'href="[^"]*/video/\d+')


def _scope(payload: Any) -> dict[str, Any]:
    """The payload's default scope, whether it is bare JSON, a wrapped capture, or an HTML page."""
    if isinstance(payload, dict):
        return (
            payload.get("__DEFAULT_SCOPE__") or payload.get("props", {}).get("pageProps") or payload
        )
    # Delimited extraction, not a regex: ``.*?`` across a multi-megabyte page is the
    # textbook quadratic backtracking case (CodeQL py/polynomial-redos), and the marker
    # is a fixed literal, so three ``str.find`` calls answer the same question in O(n).
    text = str(payload)
    marker = 'id="__UNIVERSAL_DATA_FOR_REHYDRATION__"'
    start = text.find(marker)
    if start < 0:
        return {}
    tag_end = text.find(">", start + len(marker))
    script_end = text.find("</script>", tag_end + 1) if tag_end >= 0 else -1
    if tag_end < 0 or script_end < 0:
        return {}
    try:
        data = json.loads(text[tag_end + 1 : script_end])
    except json.JSONDecodeError:
        return {}
    scope = data.get("__DEFAULT_SCOPE__") if isinstance(data, dict) else None
    return scope if isinstance(scope, dict) else {}


def video_count(payload: Any) -> int | None:
    """The account's own `videoCount`, when the page carries it. Never inferred from the items present."""
    user_detail = _scope(payload).get("webapp.user-detail") or {}
    info = user_detail.get("userInfo") or {}
    stats = info.get("stats") or (info.get("user") or {}).get("stats") or {}
    value = stats.get("videoCount")
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def items_present(payload: Any) -> int:
    """Items in the profile list, or video links in the HTML when the list is empty."""
    user_detail = _scope(payload).get("webapp.user-detail") or {}
    listed = ((user_detail.get("userInfo") or {}).get("itemList")) or []
    if listed:
        return len(listed)
    return len(VIDEO_LINK.findall(str(payload)))


def diagnose(payload: Any, *, parsed: int) -> str:
    """One word for why a capture yielded ``parsed`` records.

    ``parsed`` is passed in rather than re-derived: the parser and this diagnosis must agree about what the payload
    contains, and a disagreement is itself the signal (it reads as `unrecognised`).
    """
    if parsed:
        return ""
    if items_present(payload):
        # Content is on the page but the parser produced nothing: a parser gap, not a wall. Checked before the
        # scope gate, because a page can carry video links without any scope this file knows about.
        return "unparsed_content"
    scopes = _scope(payload)
    if not scopes or not any(scope in scopes for scope in CONTENT_SCOPES):
        return "unrecognised"
    count = video_count(payload)
    if count == 0:
        return "empty_account"
    return "session_required"
