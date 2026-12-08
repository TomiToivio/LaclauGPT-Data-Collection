"""Bounded public Threads keyword discovery, restricted to an approved organization."""

from __future__ import annotations

import json
import re
from urllib.error import URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from ..models import CollectionProvenance, NormalizedRecord
from .base import CollectionResult

ENDPOINT = "https://graph.threads.net/keyword_search"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def get_posts(url, *, headers, params, timeout, allow_redirects=False):
    request = Request(url + "?" + urlencode(params), headers=headers)
    with build_opener(NoRedirect()).open(request, timeout=timeout) as response:
        if response.status != 200:
            raise RuntimeError(f"Threads HTTP {response.status}")
        raw = response.read(2_000_001)
    if len(raw) > 2_000_000:
        raise ValueError("Threads response too large")
    return json.loads(raw)


class ThreadsCollector:
    """Requires an authorized API token with public keyword search access.

    Search is not a complete account feed. Unrelated authors and quote/repost
    content are discarded before persistence; no replies or media are fetched.
    """

    def __init__(self, handle, *, token, query, limit=20, getter=get_posts):
        self.handle = handle.removeprefix("@").casefold()
        if (
            not re.fullmatch(r"[a-z0-9_.]+", self.handle)
            or not query
            or not 1 <= limit <= 50
        ):
            raise ValueError("Invalid Threads organization search")
        if not token:
            raise ValueError("Threads public API token not configured")
        self.token = token
        self.query = query
        self.limit = limit
        self.getter = getter

    def collect(self):
        result = CollectionResult(requests_seen=1)
        try:
            payload = self.getter(
                ENDPOINT,
                headers={"Authorization": f"Bearer {self.token}"},
                params={
                    "q": self.query,
                    "search_type": "RECENT",
                    "limit": self.limit,
                    "fields": "id,username,text,timestamp,permalink,is_quote_post,reposted_post",
                },
                timeout=20,
                allow_redirects=False,
            )
        except URLError:
            raise RuntimeError("Threads API transport failed") from None
        if not isinstance(payload.get("data"), list):
            raise TypeError("Threads API did not return a post list")
        result.bodies_seen = 1
        for row in payload["data"][: self.limit]:
            if not isinstance(row, dict):
                continue
            result.raw_items_seen += 1
            url = urlsplit(str(row.get("permalink") or ""))
            if (
                str(row.get("username") or "").casefold() != self.handle
                or row.get("is_quote_post")
                or row.get("reposted_post")
                or url.scheme != "https"
                or url.netloc
                not in {
                    "threads.net",
                    "www.threads.net",
                    "threads.com",
                    "www.threads.com",
                }
                or not re.fullmatch(
                    r"/@" + re.escape(self.handle) + r"/post/[A-Za-z0-9_-]+/?",
                    url.path.casefold(),
                )
                or not all(row.get(k) for k in ("id", "timestamp", "text"))
            ):
                continue
            record = NormalizedRecord(
                document_id=str(row["id"]),
                platform="threads",
                author=self.handle,
                text=str(row["text"]),
                timestamp=str(row["timestamp"]),
                source_url=url._replace(query="", fragment="").geturl(),
                collection_provenance=CollectionProvenance(
                    module="threads-public-keyword-search",
                    visited_url=ENDPOINT,
                    metadata={
                        "sampling_limit": self.limit,
                        "coverage": "keyword_search_not_timeline",
                    },
                ),
            )
            result.records.append(record)
        if not result.records:
            result.warnings.append(
                "No matching organization posts in bounded Threads search"
            )
        return result
