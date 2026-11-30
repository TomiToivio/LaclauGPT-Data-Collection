#!/usr/bin/env python3
"""Re-date AI26 web records from the page itself, never from the collection clock (#508).

The defect: the #508 backfill stored 43 documents whose *text* is present and non-empty but whose
`handoff` says `excluded / missing_source_publication_time`. The corpus therefore has the material and
cannot use it. Re-fetching one of those pages today yields its date (`article:published_time`), so the
stored records are stale rather than undatable: the date was not extracted when they were fetched, and
nothing has revisited them since.

This tool re-reads the page, takes the publisher's own date, and rewrites only what the date decides:

    source.created_at                          the publisher's stamp
    handoff.{status,reason,published_at,revision}   recomputed by the repo's own build_handoff
    source.raw_metadata.publication_time_backfill   the previous values, so the change is reversible

Rules, in the same spirit as `backfill_ai26_language.py`:

* **Dry-run by default.** `--apply` is required to write.
* **The page decides, not the clock.** If the re-fetch yields no publication time, the record is left
  excluded. Collection time, the file mtime and "the nearest date in the text" are all refused: an
  invented date is worse than a visible gap, because a visible gap is auditable.
* **Text is never touched.** The document body, its checksum and the record's identity stay as they are;
  only the date and the handoff derived from it change.

Usage::

    python scripts/backfill_ai26_publication_time.py            # dry run, prints what it would do
    python scripts/backfill_ai26_publication_time.py --apply
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

from laclaugpt_data_collection.handoff import build_handoff
from laclaugpt_data_collection.models import CanonicalRecord
from laclaugpt_data_collection.web_fetch import canonicalize_source_url, fetch_web_child

TARGET = {
    "project_id": "ai26",
    "handoff.status": "excluded",
    "handoff.reason": "missing_source_publication_time",
    "source.platform": "web",
}

DEFAULT_TARGETS = "configs/studies/ai26.issue508.statements.json"


def target_urls(path: str) -> list[str]:
    """The explicit statement targets (#508), so a homepage is never re-dated by accident.

    Homepages and index pages legitimately carry no publication date. Running this repair over
    every undated web record would spend requests re-reading pages that will never have one; the
    targets here are the articles whose text the backfill already stored.
    """
    import json as _json

    from laclaugpt_data_collection.web_fetch import canonicalize_source_url

    rows = _json.loads(Path(path).read_text(encoding="utf-8"))
    return [
        canonicalize_source_url(str(row["url"]))
        for row in rows
        if isinstance(row, dict) and row.get("url")
    ]


def _payload(doc: dict[str, Any], created_at: str) -> dict[str, Any]:
    """The stored record with the re-read date, in the shape build_handoff expects."""
    payload = {key: value for key, value in doc.items() if key != "_id"}
    source = dict(payload.get("source") or {})
    source["created_at"] = created_at
    payload["source"] = source
    payload.setdefault("collection_id", "ai26")
    return payload


def repair_one(doc: dict[str, Any], *, fetch=fetch_web_child) -> dict[str, Any]:
    """Re-read one record's page and return the decision, without writing anything."""
    url = str(doc.get("source_url") or "")
    row = {"url": url, "status": "skipped"}
    if not url:
        return row | {"reason": "no_url"}
    outcome = fetch(url, CanonicalRecord(source_url=url), arena=str(doc.get("arena") or ""))
    fresh = outcome.record
    if fresh is None:
        return row | {"status": "unavailable", "reason": str(outcome.error or outcome.status_code or "fetch_failed")}
    created_at = (fresh.source.created_at or "").strip() if fresh.source else ""
    if not created_at:
        # The publisher's page still offers no date; leaving it excluded is the honest outcome.
        return row | {"status": "undated", "reason": "page_still_has_no_date"}
    handoff = build_handoff(_payload(doc, created_at), project_id="ai26")
    return row | {
        "status": "would_update" if handoff["status"] == "ready" else "stays_excluded",
        "created_at": created_at,
        "handoff": handoff["status"],
        "handoff_reason": handoff["reason"],
        "published_at": handoff["published_at"],
        "_handoff": handoff,
    }


def apply_one(collection, doc: dict[str, Any], decision: dict[str, Any]) -> bool:
    """Write the repaired date, guarded on the revision that was read."""
    if decision.get("status") != "would_update":
        return False
    previous = {
        "status": (doc.get("handoff") or {}).get("status"),
        "reason": (doc.get("handoff") or {}).get("reason"),
        "created_at": (doc.get("source") or {}).get("created_at"),
    }
    result = collection.update_one(
        {"_id": doc["_id"], "project_id": "ai26",
         "handoff.revision": (doc.get("handoff") or {}).get("revision")},
        {"$set": {
            "source.created_at": decision["created_at"],
            "handoff": decision["_handoff"],
            "source.raw_metadata.publication_time_backfill": previous,
        }},
    )
    return bool(result.matched_count)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="write the repaired dates")
    parser.add_argument("--limit", type=int, default=200)
    parser.add_argument("--targets", default=DEFAULT_TARGETS,
                        help="JSON list of statement targets; only their URLs are re-dated")
    parser.add_argument("--review-dir", help="optional ignored directory for a JSONL decision log")
    args = parser.parse_args()

    from pymongo import MongoClient

    uri = os.environ["LACLAUGPT_MONGODB_URI"]
    database = os.environ["LACLAUGPT_MONGODB_DATABASE"]
    log = open(  # noqa: SIM115 - a decision log outlives the loop by design
        os.path.join(args.review_dir, "publication_time_backfill.jsonl"), "w", encoding="utf-8"
    ) if args.review_dir else None
    with MongoClient(uri, serverSelectionTimeoutMS=8000) as mongo:
        collection = mongo[database]["ai26__records"]
        wanted = set(target_urls(args.targets)) if args.targets else None
        totals = {"updated": 0, "would_update": 0, "undated": 0, "unavailable": 0,
                  "stays_excluded": 0, "not_a_target": 0}
        examined = 0
        for doc in collection.find(TARGET):
            if wanted is not None and canonicalize_source_url(str(doc.get("source_url") or "")) not in wanted:
                # Homepages and index pages legitimately carry no date; leave them alone.
                totals["not_a_target"] += 1
                continue
            if examined >= args.limit:
                break
            examined += 1
            decision = repair_one(doc)
            if args.apply and apply_one(collection, doc, decision):
                totals["updated"] += 1
                decision["applied"] = True
            totals[decision["status"]] = totals.get(decision["status"], 0) + 1
            line = json.dumps({k: v for k, v in decision.items() if not k.startswith("_")},
                              ensure_ascii=False)
            print(line)
            if log:
                log.write(line + "\n")
    if log:
        log.close()
    print(json.dumps({"apply": args.apply} | totals))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
