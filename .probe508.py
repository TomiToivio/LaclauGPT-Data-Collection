"""Which of the #508 records are undated, and does the page actually carry a date?

Run from the Data-Collection repo so the repo's own fetcher is used. Read-only: it reads Mongo to
find the excluded records and fetches public pages, writing nothing anywhere.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from laclaugpt_data_collection.web_fetch import (  # noqa: E402
    canonicalize_source_url,
    fetch_html_page_with_transport,
)

SIGNALS = {
    "article:published_time": re.compile(r"article:published_time[^>]+content=[\"']([^\"']+)", re.I),
    "jsonld_datePublished": re.compile(r"\"datePublished\"\s*:\s*\"([^\"]+)\"", re.I),
    "time[datetime]": re.compile(r"<time[^>]+datetime=[\"']([^\"']+)[\"']", re.I),
    "og:published_time": re.compile(r"og:published_time[^>]+content=[\"']([^\"']+)", re.I),
    "citation_publication_date": re.compile(
        r"citation_publication_date[^>]+content=[\"']([^\"']+)", re.I
    ),
    "meta[name=date]": re.compile(r"<meta[^>]+name=[\"']date[\"'][^>]+content=[\"']([^\"']+)", re.I),
    "dc.date": re.compile(r"dc\.date[^>]+content=[\"']([^\"']+)", re.I),
    "jsonld_uploadDate": re.compile(r"\"uploadDate\"\s*:\s*\"([^\"]+)\"", re.I),
    "time_pubdate_text": re.compile(r"(\d{1,2}\s+\w+\s+20\d\d|\w+\s+\d{1,2},\s+20\d\d)"),
    "url_path_date": re.compile(r"/(20\d\d)/(\d{2})/(\d{2})/"),
}


def probe(url: str) -> dict:
    got = fetch_html_page_with_transport(url, timeout_seconds=20.0)
    if got is None:
        return {"url": url, "fetched": False, "signals": {}, "transport": None}
    final_url, html, transport = got
    found: dict[str, list[str]] = {}
    for name, pattern in SIGNALS.items():
        hits = [m.group(0)[:80] for m in pattern.finditer(html)][:2]
        if hits:
            found[name] = hits
    return {"url": url, "fetched": True, "final_url": final_url, "transport": transport,
            "signals": found, "bytes": len(html)}


def main() -> int:
    import os

    from pymongo import MongoClient

    uri, db_name = os.environ["LACLAUGPT_MONGODB_URI"], os.environ["LACLAUGPT_MONGODB_DATABASE"]
    db = MongoClient(uri)[db_name]
    rows = json.loads(
        Path("configs/studies/ai26.issue508.statements.json").read_text(encoding="utf-8")
    )
    targets = [canonicalize_source_url(str(r["url"])) for r in rows if isinstance(r, dict) and r.get("url")]
    out = []
    for url in targets:
        doc = db["ai26__records"].find_one(
            {"project_id": "ai26", "source_url": url},
            {"handoff": 1, "source_url": 1},
        )
        reason = ((doc or {}).get("handoff") or {}).get("reason")
        if reason != "missing_source_publication_time":
            continue
        result = probe(url)
        out.append(result)
        print(json.dumps(result, ensure_ascii=False)[:400], flush=True)
    Path("/tmp/issue508_dates.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
    print(f"\nprobed {len(out)} undated records")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
