"""Safe bounded retrieval for auto-registered public RSS/Atom feeds."""

from __future__ import annotations

from urllib.parse import urlsplit

import httpx

from ..web_fetch import _public_host


def fetch_feed_bytes(url: str, *, max_bytes: int = 2_000_000) -> bytes:
    """No redirects, private hosts, media or arbitrary-size downloads."""
    parsed = urlsplit(url)
    if (
        parsed.scheme not in ("http", "https")
        or parsed.username
        or parsed.password
        or parsed.port not in (80, 443, None)
        or not _public_host(url)
    ):
        raise ValueError("unsafe feed URL")
    with httpx.Client(timeout=20, follow_redirects=False, trust_env=False) as client:
        with client.stream("GET", url) as response:
            response.raise_for_status()
            content_type = response.headers.get("content-type", "").split(";")[0].lower()
            if content_type not in {
                "application/rss+xml",
                "application/atom+xml",
                "application/xml",
                "text/xml",
            }:
                raise ValueError("not a public RSS/Atom feed")
            body = bytearray()
            for chunk in response.iter_bytes():
                body.extend(chunk)
                if len(body) > max_bytes:
                    raise ValueError("feed too large")
            return bytes(body)
