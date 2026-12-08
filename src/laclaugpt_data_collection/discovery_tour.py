"""Bounded public search navigation for AI26; never an author watchlist."""

from __future__ import annotations

from urllib.parse import parse_qs, quote, urlsplit

MAX_QUERIES = 60


def discovery_rows(queries: list[dict], platforms: list[str]) -> list[dict]:
    if len(queries) > MAX_QUERIES:
        raise ValueError("Too many discovery queries in one tour")
    result = []
    for row in queries:
        platform, term = row["platform"], row["query"].strip()
        region = row["region"]
        if region not in {"FI", "GLOBAL_AI"} or not term or len(term) > 100:
            raise ValueError("Invalid discovery scope or term")
        if platform not in {"x", "instagram", "tiktok"}:
            raise ValueError("Unsupported discovery platform")
        if platform not in platforms:
            continue
        if platform == "instagram":
            tag = term.removeprefix("#")
            if not tag or not all(c.isalnum() or c == "_" for c in tag):
                raise ValueError("Instagram discovery requires one public hashtag")
            url = f"https://www.instagram.com/explore/tags/{quote(tag)}/"
        elif platform == "x":
            url = f"https://x.com/search?q={quote(term)}&f=live"
        else:
            url = f"https://www.tiktok.com/search?q={quote(term)}"
        result.append(
            {
                "platform": platform,
                "name": term,
                "kind": "discovery",
                "region": region,
                "url": url,
            }
        )
    return result


def discovery_match(rows: list[dict], platform: str, url: str) -> dict | None:
    observed = urlsplit(url)
    for row in rows:
        expected = urlsplit(row["url"])
        if platform != row["platform"] or observed.hostname != expected.hostname:
            continue
        if observed.path.rstrip("/") != expected.path.rstrip("/"):
            continue
        if parse_qs(observed.query).get("q") != parse_qs(expected.query).get("q"):
            continue
        return row
    return None
