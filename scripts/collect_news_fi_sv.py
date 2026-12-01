#!/usr/bin/env python3
"""Collect Finnish and Swedish AI news: keyword-filtered, full-text, translated (#553).

Run by the two-hourly wrapper (`scripts/run_ai26_news_collect.sh`), not by the hourly AI26 rotation: a
news poll costs five feed reads plus a few article fetches, and the issue asks for two hours, not one.

    python scripts/collect_news_fi_sv.py --dry-run            # poll and extract, write nothing
    python scripts/collect_news_fi_sv.py --apply              # ingest through the shared sink
    python scripts/collect_news_fi_sv.py --apply --no-translate

Every decision that a reader would want to audit — which entries were refused and why, which bodies came
from a fallback, which translations failed — is printed as one JSON object per source.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from laclaugpt_data_collection.collectors.news_fi_sv import (  # noqa: E402
    SOURCE_RULES,
    NewsItem,
    build_record_data,
    entry_categories,
    entry_qualifies,
    extract_body,
    is_paywalled,
    translate_markdown,
)
from laclaugpt_data_collection.web_fetch import canonicalize_source_url  # noqa: E402

FEED_UA = "Mozilla/5.0 (compatible; LaclauGPT-Data-Collection/0.1; +research; news-fi-sv)"
ARTICLE_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0 Safari/537.36"
)
MAX_HTML_BYTES = 4_000_000


def fetch_feed(url: str, *, timeout: float = 20.0, client: httpx.Client | None = None) -> bytes:
    """Read a feed with an explicit UA; `feedparser`'s own fetch sends one publishers refuse."""
    own = client is None
    client = client or httpx.Client(
        timeout=timeout, follow_redirects=True, headers={"User-Agent": FEED_UA}
    )
    try:
        response = client.get(url)
        response.raise_for_status()
        return response.content
    finally:
        if own:
            client.close()


def fetch_article(url: str, *, timeout: float = 20.0, client: httpx.Client | None = None) -> str:
    """Retrieve one article's HTML, bounded, without media."""
    own = client is None
    client = client or httpx.Client(
        timeout=timeout,
        follow_redirects=True,
        headers={"User-Agent": ARTICLE_UA, "Accept-Language": "fi,sv;q=0.9,en;q=0.5"},
    )
    try:
        response = client.get(url)
        response.raise_for_status()
        return response.text[:MAX_HTML_BYTES]
    finally:
        if own:
            client.close()


def qualified_entries(payload: bytes, source: str) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Filter a feed to the entries its publisher rule admits, counting every refusal reason.

    Counting refusals per reason is what makes a quiet week distinguishable from a broken filter.
    """
    import feedparser

    rule = SOURCE_RULES[source]
    parsed = feedparser.parse(payload)
    counts = {"entries": len(parsed.entries), "paywalled": 0, "no_keyword": 0}
    admitted: list[dict[str, Any]] = []
    for entry in parsed.entries:
        title = str(getattr(entry, "title", "") or "")
        description = str(getattr(entry, "summary", "") or getattr(entry, "description", "") or "")
        categories = entry_categories(entry)
        if is_paywalled(rule, categories):
            counts["paywalled"] += 1
            continue
        if not entry_qualifies(rule, title=title, description=description, categories=categories):
            counts["no_keyword"] += 1
            continue
        admitted.append(
            {
                "url": str(getattr(entry, "link", "") or ""),
                "title": title.strip(),
                "published": str(
                    getattr(entry, "published", "") or getattr(entry, "updated", "") or ""
                ),
                "author": str(getattr(entry, "author", "") or ""),
                "categories": categories,
            }
        )
    return admitted, counts


def collect_source(
    source: str,
    *,
    limit: int,
    translate: bool,
    feed_client: httpx.Client | None = None,
    article_client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Poll one publisher and return the admitted articles with their bodies attached."""
    rule = SOURCE_RULES[source]
    report: dict[str, Any] = {"source": source, "feed": rule["feed_url"], "items": [], "errors": []}
    try:
        payload = fetch_feed(rule["feed_url"], client=feed_client)
    except Exception as exc:  # noqa: BLE001 - a dead feed is reported, never fatal to the run
        report["errors"].append({"stage": "feed", "error": type(exc).__name__})
        return report

    admitted, counts = qualified_entries(payload, source)
    report.update(counts)
    for entry in admitted[:limit]:
        item = NewsItem(
            source=source,
            url=entry["url"],
            canonical_url=canonicalize_source_url(entry["url"]),
            title=entry["title"],
            language=rule["language"],
            published=entry["published"],
            categories=entry["categories"],
            author=entry["author"],
        )
        try:
            html = fetch_article(item.url, client=article_client)
        except Exception as exc:  # noqa: BLE001
            report["errors"].append(
                {"stage": "article", "url": item.url, "error": type(exc).__name__}
            )
            continue
        item.body = extract_body(html, rule["container"])
        item.retrieval = "http"
        if item.body.get("status") != "ok":
            report["errors"].append(
                {"stage": "extract", "url": item.url, "status": item.body.get("status")}
            )
        if translate and item.body.get("markdown"):
            item.translation = translate_markdown(
                item.body["markdown"], source_language=rule["language"]
            )
        report["items"].append(item)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Ingest into the shared store")
    parser.add_argument("--dry-run", action="store_true", help="Poll and extract only (default)")
    parser.add_argument("--sources", nargs="*", default=sorted(SOURCE_RULES))
    parser.add_argument("--limit", type=int, default=5, help="Articles per source per run")
    parser.add_argument("--no-translate", action="store_true")
    parser.add_argument("--json", action="store_true", help="One JSON line per source")
    args = parser.parse_args(argv)

    sink = None
    if args.apply:
        from laclaugpt_data_collection.config import Settings
        from laclaugpt_data_collection.distributed_capture import DistributedCaptureSink

        settings = Settings()
        if settings.project_id != "ai26" or not settings.ai26_text_only or not settings.mongodb_uri:
            parser.error("AI26 text-only shared MongoDB settings required for --apply")
        sink = DistributedCaptureSink(settings)

    collected_at = datetime.now(UTC).isoformat()
    summary: list[dict[str, Any]] = []
    created_total = 0
    seen: set[str] = set()
    for source in args.sources:
        if source not in SOURCE_RULES:
            parser.error(f"unknown source {source!r}; known: {', '.join(sorted(SOURCE_RULES))}")
        report = collect_source(source, limit=args.limit, translate=not args.no_translate)
        ingested = created = 0
        for item in report["items"]:
            # One run may see the same article from two feeds (a publisher syndicates its own story);
            # the canonical URL is the identity, so the second sighting is not a second record.
            if item.canonical_url in seen or not item.body.get("markdown"):
                continue
            seen.add(item.canonical_url)
            if sink is not None:
                _, was_created = sink.ingest_with_status(
                    build_record_data(item, collected_at=collected_at)
                )
                ingested += 1
                created += int(was_created)
        row = {
            "source": source,
            "entries": report.get("entries", 0),
            "paywalled": report.get("paywalled", 0),
            "no_keyword": report.get("no_keyword", 0),
            "admitted": len(report["items"]),
            "bodies_ok": sum(1 for item in report["items"] if item.body.get("status") == "ok"),
            "translated": sum(
                1 for item in report["items"] if item.translation.get("status") == "ok"
            ),
            "ingested": ingested,
            "created": created,
            "errors": report["errors"],
        }
        if args.json:
            print(json.dumps(row, ensure_ascii=False))
        else:
            print(
                f"{source}: entries={row['entries']} admitted={row['admitted']} "
                f"bodies_ok={row['bodies_ok']} translated={row['translated']} "
                f"created={row['created']} errors={len(row['errors'])}",
                file=sys.stderr,
            )
        summary.append(row)
        created_total += created

    if args.json:
        print(
            json.dumps(
                {
                    "totals": {
                        "sources": len(summary),
                        "admitted": sum(row["admitted"] for row in summary),
                        "bodies_ok": sum(row["bodies_ok"] for row in summary),
                        "translated": sum(row["translated"] for row in summary),
                        "created": created_total,
                    }
                },
                ensure_ascii=False,
            )
        )
    return 0 if any(row["entries"] for row in summary) else 2


if __name__ == "__main__":
    raise SystemExit(main())
