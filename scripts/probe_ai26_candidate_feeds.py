#!/usr/bin/env python3
"""Verify which candidate feeds are real, then say so (#508).

Part 2 of the issue asks for ongoing collection of the named actors, and forbids guessing handles or
feed URLs. This probes candidates and reports what each URL actually returned: status, content type,
feed type, item count and newest item date. A URL that does not parse as a feed is reported as such —
a 200 that returns an HTML page is not a feed, and registering it would be the guess the issue rules
out.

    python scripts/probe_ai26_candidate_feeds.py data/config/ai26_feed_candidates.toml
"""
from __future__ import annotations

import argparse
import json
import tomllib
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

USER_AGENT = "LaclauGPT-AI26-feed-verify/1.0 (+research)"
TIMEOUT = 25


def _fetch(url: str) -> tuple[int, str, bytes]:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:  # noqa: S310 - manifest URLs
            return response.status, response.headers.get("Content-Type", ""), response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers.get("Content-Type", "") if exc.headers else "", b""
    except Exception:  # noqa: BLE001 - DNS, TLS, timeouts: all "not reachable"
        return 0, "", b""


def _newest(root: ET.Element) -> str:
    stamps = [text for text in (node.text for node in root.iter()) if text and len(text) > 8]
    parsed: list[datetime] = []
    for stamp in stamps:
        value = stamp.strip()
        try:
            when = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            try:
                when = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        parsed.append(when)
    return max(parsed).isoformat(timespec="seconds") if parsed else ""


def probe(url: str) -> dict[str, Any]:
    status, content_type, body = _fetch(url)
    result: dict[str, Any] = {
        "url": url,
        "http_status": status,
        "content_type": content_type.split(";")[0],
        "verdict": "unreachable",
    }
    if status != 200 or not body:
        return result
    try:
        root = ET.fromstring(body)  # noqa: S314 - feeds are untrusted by definition
    except ET.ParseError:
        result["verdict"] = "not-a-feed"
        return result
    tag = root.tag.split("}")[-1].lower()
    items = [node for node in root.iter() if node.tag.split("}")[-1].lower() in {"item", "entry"}]
    result.update(
        feed_kind={"rss": "rss", "rdf": "rss", "feed": "atom"}.get(tag, tag),
        items=len(items),
        newest=_newest(root),
        verdict="feed" if items else "empty-feed",
    )
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args(argv)

    candidates = tomllib.loads(args.manifest.read_text(encoding="utf-8")).get("candidate", [])
    rows: list[dict[str, Any]] = []
    for entry in candidates:
        row = {"actor": entry.get("actor", ""), "note": entry.get("note", ""), **probe(entry["url"])}
        rows.append(row)
        if not args.json:
            print(
                f"{row['verdict']:12s} {str(row.get('items', '-')):>4} "
                f"{row.get('newest', '') or '-':20s} {row['actor'][:26]:26s} {row['url']}"
            )
    if args.json:
        print(json.dumps(rows, indent=2))
    feeds = [r for r in rows if r["verdict"] == "feed"]
    print(
        json.dumps(
            {"candidates": len(rows), "feeds": len(feeds), "not_a_feed": sum(r["verdict"] == "not-a-feed" for r in rows)}
        )
    )
    return 0 if feeds else 1


if __name__ == "__main__":
    raise SystemExit(main())
