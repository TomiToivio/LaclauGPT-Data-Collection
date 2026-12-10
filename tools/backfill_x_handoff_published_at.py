#!/usr/bin/env python3
"""Re-derive the handoff publication time for the #680-repaired X records.

Issue #706: the #680 backfill repaired ``content.text``,
``source.created_at`` and ``source.raw_metadata.unix_timestamp`` from the raw
payload, but the handoff envelope stored on those documents still carries
``handoff.published_at = null``, so the time-ordered handoff index cannot
serve them. This tool rebuilds exactly that one derived field from the now
present source time via the canonical ``build_handoff`` derivation and writes
it **through the canonical store** (``apply_ai26_handoff_published_at``).

Safety rules
------------
* **Dry run is the default.** ``--apply`` is required to write.
* A record with a non-empty ``handoff.published_at`` is never selected and
  never overwritten.
* Only ``handoff.published_at`` is written, plus a provenance entry naming the
  run; no other field is touched.
* The selection count must be within ``--tolerance`` of ``--expected``;
  otherwise nothing is written and the tool exits 3.

Usage
-----
    python tools/backfill_x_handoff_published_at.py                 # dry run
    python tools/backfill_x_handoff_published_at.py --apply
    python tools/backfill_x_handoff_published_at.py --apply --spot-check 5
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import UTC, datetime
from typing import Any

from laclaugpt_data_collection.handoff import build_handoff
from laclaugpt_data_collection.storage.remote import MongoRecordStore

TOOL = "backfill-x-handoff-published-at/1"


def derive_published_at(doc: dict[str, Any]) -> str | None:
    """Return the canonical handoff publication time derived from the record."""
    handoff = build_handoff(doc, project_id="ai26")
    return handoff.get("published_at")


def make_provenance(*, run_id: str, visited_url: str, now: str | None = None) -> dict[str, Any]:
    now = now or datetime.now(UTC).isoformat()
    return {
        "stage": "backfill",
        "collector": TOOL,
        "collector_version": "1",
        "module": "backfill-x-handoff-published-at",
        "module_version": "1",
        "method": "recompute-handoff-published-at",
        "captured_at": now,
        "created_at": None,
        "provenance_id": "",
        "capture_id": "",
        "run_id": run_id,
        "git_commit": "",
        "model": None,
        "model_version": None,
        "visited_url": visited_url,
        "metadata": {
            "issue": 706,
            "derived_fields": ["handoff.published_at"],
            "note": "handoff publication time rebuilt from the #680-repaired source time",
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uri", default=os.environ.get("LACLAUGPT_MONGODB_URI"))
    parser.add_argument("--database", default=os.environ.get("LACLAUGPT_MONGODB_DATABASE"))
    parser.add_argument("--collection", default="ai26__records")
    parser.add_argument("--apply", action="store_true", help="write; default is a dry run")
    parser.add_argument("--expected", type=int, default=834)
    parser.add_argument("--tolerance", type=int, default=60)
    parser.add_argument("--spot-check", type=int, default=5)
    parser.add_argument("--run-id", default=None)
    args = parser.parse_args(argv)

    if not args.uri or not args.database:
        raise SystemExit("set LACLAUGPT_MONGODB_URI and LACLAUGPT_MONGODB_DATABASE, or pass --uri/--database")

    run_id = args.run_id or f"backfill-x-handoff-published-{datetime.now(UTC):%Y%m%dT%H%M%SZ}"
    store = MongoRecordStore(args.uri, args.database, args.collection, "ai26", ensure_indexes=False)

    candidates = store.ai26_handoff_published_candidates(limit=10000)
    report: dict[str, Any] = {
        "tool": TOOL,
        "run_id": run_id,
        "collection": f"{args.database}.{args.collection}",
        "selected": len(candidates),
        "expected": args.expected,
        "tolerance": args.tolerance,
        "applied": False,
    }

    if abs(len(candidates) - args.expected) > args.tolerance:
        report["status"] = "refused"
        report["reason"] = (
            f"selection {len(candidates)} differs from expected {args.expected} "
            f"by more than {args.tolerance}; refusing to write"
        )
        print(json.dumps(report, indent=2))
        return 3

    planned = []
    skipped_no_source_time = 0
    for doc in candidates:
        published = derive_published_at(doc)
        if published is None:
            skipped_no_source_time += 1
            continue
        planned.append((doc, published))

    report["planned"] = len(planned)
    report["skipped_no_source_time"] = skipped_no_source_time
    report["sample"] = [
        {"source_url": doc.get("source_url"),
         "published_at": published[:25]}
        for doc, published in planned[:5]
    ]

    if args.apply:
        modified = 0
        for doc, published in planned:
            modified += int(store.apply_ai26_handoff_published_at(
                doc,
                published_at=published,
                provenance=make_provenance(run_id=run_id,
                                           visited_url=doc.get("source_url") or ""),
            ))
        report["applied"] = True
        report["modified"] = modified
        remaining = len(store.ai26_handoff_published_candidates(limit=10000))
        report["remaining_without_published_at"] = remaining
        checks = []
        for doc, published in planned[: max(0, args.spot_check)]:
            stored = store.ai26_x_backfill_read(doc["_id"])
            checks.append({
                "source_url": doc.get("source_url"),
                "published_at_matches": ((stored or {}).get("handoff") or {}).get(
                    "published_at") == published,
                "provenance_backfill": any(
                    (p or {}).get("run_id") == run_id for p in (stored or {}).get("provenance") or []
                ),
            })
        report["spot_check"] = checks
        report["status"] = "ok" if all(c["published_at_matches"] for c in checks) else "check_failed"
    else:
        report["status"] = "dry_run"

    print(json.dumps(report, indent=2, default=str))
    return 0 if report["status"] in {"dry_run", "ok"} else 4


if __name__ == "__main__":
    raise SystemExit(main())