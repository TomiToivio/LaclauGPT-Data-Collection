#!/usr/bin/env python3
"""Fetch public pages through the optional Minet backend into the AI26 corpus (issue #517).

Narrow on purpose: this is *fetch these public HTML pages and give me their text*, not a second
all-platform scraper. PDFs, images, audio and video are excluded by the backend itself, so AI26
stays text-first and no object storage is touched.

Dry run by default.

    python scripts/collect_minet_pages.py --url https://example.org/article
    python scripts/collect_minet_pages.py --urls-file seeds.txt --apply

When Minet is not installed the command says so and exits 2 — the default collectors never import
this path.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from laclaugpt_data_collection.collectors.minet_backend import (  # noqa: E402
    canonical_url,
    fetch_pages,
    minet_available,
    minet_version,
    page_provenance,
)


def _statement_builder():
    """Reuse the statement builder: it already produces a canonical record from a fetched text."""
    path = ROOT / "scripts" / "backfill_ai26_statements.py"
    spec = importlib.util.spec_from_file_location("backfill_statements", path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    sys.modules["backfill_statements"] = module
    spec.loader.exec_module(module)
    return module


def _title_of(html: str) -> str:
    """The page's own <title>, trimmed. Not a guess: an empty value is recorded as empty."""
    import re

    match = re.search(r"<title[^>]*>(.*?)</title>", html, flags=re.IGNORECASE | re.DOTALL)
    return " ".join(match.group(1).split()) if match else ""


def _read_seeds(args: argparse.Namespace) -> list[str]:
    seeds: list[str] = list(args.url or [])
    if args.urls_file:
        for line in Path(args.urls_file).read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                seeds.append(line.split(",")[0].strip())
    return seeds


def _record_for(
    url: str, page, *, title: str, text: str, language: str, args: argparse.Namespace, builder
) -> Any:
    entry = {
        "id": f"minet:{hashlib.sha256(canonical_url(url).encode()).hexdigest()[:16]}",
        "url": canonical_url(url),
        "title": title,
        "actor": "",
        "lang": language,
        "region": args.region,
        "arena": args.arena,
        "kind": "web_page",
        "published": "",
        "note": f"fetched through the optional Minet backend ({args.seed_label})",
    }
    fetched = {
        "final_url": page.resolved_url or canonical_url(url),
        "http_status": int(page.http_status) if str(page.http_status).isdigit() else None,
        "content_type": page.mimetype or "text/html",
        "is_pdf": False,
        "text": text,
        "page_meta": {
            "title": title,
            "author": "",
            "published": "",
            "site": page.resolved_url.split("/")[2] if "//" in page.resolved_url else "",
        },
        "extra": {
            "retrieval_method": "minet-fetch",
            "text_coverage": "full_text",
            "backend": "minet",
            "backend_version": args.minet_version,
            "seed": args.seed_label,
            "query": args.seed_label,
            "backend_provenance": page_provenance(
                page,
                seed=args.seed_label,
                query=args.seed_label,
                version=args.minet_version,
                extracted_chars=len(text),
            ),
        },
        "sha256": hashlib.sha256(page.body.encode("utf-8", "replace")).hexdigest(),
        "bytes": len(page.body.encode("utf-8", "replace")),
    }
    return builder.build_record(entry, fetched)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", action="append", help="page to fetch (repeatable)")
    parser.add_argument("--urls-file", help="text file with one URL per line")
    parser.add_argument("--seed-label", default="ad-hoc", help="what selected these URLs")
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--timeout", type=int, default=30)
    parser.add_argument("--retries", type=int, default=1)
    parser.add_argument(
        "--throttle", type=float, default=0.0, help="pause between requests, seconds"
    )
    parser.add_argument("--region", default="", help="AI26 region label for the records")
    parser.add_argument(
        "--arena", default="", help="AI26 arena (elites, parliamentary, grassroots)"
    )
    parser.add_argument("--apply", action="store_true", help="write canonical records to the store")
    args = parser.parse_args(argv)

    if not minet_available():
        print(
            "minet is not installed: install the optional extra with "
            "`pip install -e '.[web-mining]'`. The default collectors do not need it.",
            file=sys.stderr,
        )
        return 2

    seeds = _read_seeds(args)
    if not seeds:
        print("nothing to do: pass --url or --urls-file", file=sys.stderr)
        return 2

    args.minet_version = minet_version()
    builder = _statement_builder()
    pages = fetch_pages(
        seeds,
        threads=args.threads,
        timeout=args.timeout,
        retries=args.retries,
        throttle=args.throttle,
    )

    from laclaugpt_data_collection.rss_body_enrichment import extract_body_text

    store = None
    if args.apply:
        from laclaugpt_data_collection.config import Settings
        from laclaugpt_data_collection.factory import build_record_store

        store = build_record_store(Settings())

    results: list[dict[str, Any]] = []
    for page in pages:
        record: dict[str, Any] = {"url": page.url, "status": page.http_status}
        if not page.ok:
            record.update(result="failed", reason=page.failure_reason)
            results.append(record)
            print(json.dumps(record, ensure_ascii=False))
            continue
        # `extract_body_text` returns the article text only; the title comes from the page itself.
        text = extract_body_text(page.body)
        title = _title_of(page.body)
        record.update(chars=len(text), title=title)
        if len(text.strip()) < 200:
            record.update(result="failed", reason="extracted text too short to be a document")
            results.append(record)
            print(json.dumps(record, ensure_ascii=False))
            continue
        if store is None:
            record["result"] = "dry-run"
        else:
            stored = _record_for(
                page.url,
                page,
                title=title,
                text=text,
                language="",
                args=args,
                builder=builder,
            )
            inserted = store.upsert(stored)
            record["result"] = "inserted" if inserted else "present"
        results.append(record)
        print(json.dumps(record, ensure_ascii=False))

    summary = {
        "targets": len(results),
        "ok": sum(1 for item in results if item["result"] in {"inserted", "present", "dry-run"}),
        "failed": sum(1 for item in results if item["result"] == "failed"),
        "inserted": sum(1 for item in results if item["result"] == "inserted"),
        "present": sum(1 for item in results if item["result"] == "present"),
        "chars": sum(int(item.get("chars", 0)) for item in results),
        "backend": "minet",
        "backend_version": args.minet_version,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "applied": bool(args.apply),
    }
    print(json.dumps({"summary": summary}, ensure_ascii=False))
    return 0 if summary["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
