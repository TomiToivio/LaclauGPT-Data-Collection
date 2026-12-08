#!/usr/bin/env python3
"""Backfill post text and timestamps for X records captured under the old details shape.

Issue #638 (fixed in #639) made the X mapper read `raw_capture.payload.details.full_text`
and `details.created_at_ms`. Records captured before that fix kept an empty
`content.text`, a null `source.created_at` and `source.raw_metadata.unix_timestamp = 0`,
although their raw payloads are intact. Until they are repaired they cannot be used as
time-ordered evidence.

This tool repairs only those records, from their own raw payload, and only where the
target field is empty:

* `content.text`            <- payload.details.full_text
* `source.created_at`       <- payload.details.created_at_ms (epoch ms, UTC ISO)
* `source.raw_metadata.unix_timestamp` <- same ms value

Safety rules
------------
* **Dry run is the default.** `--apply` is required to write.
* The selection count must be within `--tolerance` of `--expected`; otherwise nothing is
  written and the tool exits 3. A sudden jump means the query is wrong, not that more
  records need repair.
* A non-empty target field is never overwritten.
* Field-level `$set` is used deliberately instead of replacing the document: a
  whole-document rewrite is exactly the failure mode #607 and #674 fixed.
* Every repaired record gets a `provenance` entry naming the run and tool version, so a
  backfilled record is distinguishable from one captured after the fix.

Usage
-----
    python tools/backfill_x_details_fields.py                 # dry run, expect 834
    python tools/backfill_x_details_fields.py --apply
    python tools/backfill_x_details_fields.py --apply --spot-check 10
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import UTC, datetime
from typing import Any

TOOL = "backfill-x-details/1"
STAGE = "backfill"


def derive(payload: Any) -> dict[str, Any] | None:
    """Return the three derived fields from a raw X payload, or None if unusable."""
    if not isinstance(payload, dict):
        return None
    details = payload.get("details")
    if not isinstance(details, dict):
        return None
    text = details.get("full_text")
    created_ms = details.get("created_at_ms")
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        created_ms = int(created_ms)
    except (TypeError, ValueError):
        return None
    if created_ms <= 0:
        return None
    created_at = datetime.fromtimestamp(created_ms / 1000, tz=UTC).isoformat()
    return {"text": text, "created_at": created_at, "unix_timestamp": created_ms}


def needs_repair(doc: dict[str, Any]) -> bool:
    """True only for X records whose derived fields are still empty."""
    source = doc.get("source") or {}
    if str(source.get("platform") or "").lower() != "x":
        return False
    raw = source.get("raw_metadata") or {}
    unix = raw.get("unix_timestamp")
    created = source.get("created_at")
    text = ((doc.get("content") or {}).get("text") or "").strip()
    return unix in (0, None) or not created or not text


def plan_update(doc: dict[str, Any], *, run_id: str, now: str | None = None) -> dict[str, Any] | None:
    """Build the $set/$push update for one document, never touching a non-empty field."""
    if not needs_repair(doc):
        return None
    derived = derive((doc.get("raw_capture") or {}).get("payload"))
    if derived is None:
        return None
    now = now or datetime.now(UTC).isoformat()
    source = doc.get("source") or {}
    raw = source.get("raw_metadata") or {}
    set_fields: dict[str, Any] = {}

    text = ((doc.get("content") or {}).get("text") or "").strip()
    if not text:
        set_fields["content.text"] = derived["text"]
    if source.get("created_at") in (None, ""):
        set_fields["source.created_at"] = derived["created_at"]
    if raw.get("unix_timestamp") in (0, None):
        set_fields["source.raw_metadata.unix_timestamp"] = derived["unix_timestamp"]

    if not set_fields:
        return None
    provenance = {
        "stage": STAGE,
        "collector": TOOL,
        "collector_version": "1",
        "module": "backfill-x-details",
        "module_version": "1",
        "method": "derive-from-raw-payload",
        "captured_at": now,
        "created_at": None,
        "provenance_id": "",
        "capture_id": "",
        "run_id": run_id,
        "git_commit": "",
        "model": None,
        "model_version": None,
        "visited_url": doc.get("source_url"),
        "metadata": {
            "issue": 680,
            "derived_fields": sorted(set_fields),
            "note": "post text and timestamp recovered from raw_capture.payload.details",
        },
    }
    return {"$set": set_fields, "$push": {"provenance": provenance}}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uri", default=os.environ.get("LACLAUGPT_MONGODB_URI"))
    parser.add_argument("--database", default=os.environ.get("LACLAUGPT_MONGODB_DATABASE"))
    parser.add_argument("--collection", default="ai26__records")
    parser.add_argument("--apply", action="store_true", help="write; default is a dry run")
    parser.add_argument("--expected", type=int, default=834)
    parser.add_argument("--tolerance", type=int, default=25)
    parser.add_argument("--spot-check", type=int, default=10)
    parser.add_argument("--run-id", default=None)
    args = parser.parse_args(argv)

    if not args.uri or not args.database:
        raise SystemExit("set LACLAUGPT_MONGODB_URI and LACLAUGPT_MONGODB_DATABASE, or pass --uri/--database")
    from pymongo import MongoClient

    run_id = args.run_id or f"backfill-x-details-{datetime.now(UTC):%Y%m%dT%H%M%SZ}"
    client = MongoClient(args.uri, serverSelectionTimeoutMS=15000)
    collection = client[args.database][args.collection]

    query = {
        "source.platform": "x",
        "$or": [
            {"source.raw_metadata.unix_timestamp": {"$in": [0, None]}},
            {"source.created_at": {"$in": [None, ""]}},
            {"content.text": {"$in": [None, ""]}},
        ],
    }
    candidates = list(collection.find(query))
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
        client.close()
        return 3

    updates = []
    skipped_no_payload = 0
    for doc in candidates:
        update = plan_update(doc, run_id=run_id)
        if update is None:
            skipped_no_payload += 1
            continue
        updates.append((doc["_id"], update))

    report["planned"] = len(updates)
    report["skipped_no_payload"] = skipped_no_payload
    report["sample"] = [
        {"source_url": d.get("source_url"), "fields": sorted(u["$set"])}
        for d, (_, u) in zip(candidates, updates[:5])
    ]

    if args.apply:
        modified = 0
        for doc_id, update in updates:
            modified += collection.update_one({"_id": doc_id}, update).modified_count
        report["applied"] = True
        report["modified"] = modified
        remaining = collection.count_documents(
            {"source.platform": "x", "source.raw_metadata.unix_timestamp": {"$in": [0, None]}}
        )
        report["remaining_zero_timestamp"] = remaining
        checks = []
        for doc_id, _ in updates[: max(0, args.spot_check)]:
            doc = collection.find_one({"_id": doc_id})
            if doc is None:
                continue
            payload = (doc.get("raw_capture") or {}).get("payload") or {}
            details = payload.get("details") or {}
            checks.append(
                {
                    "source_url": doc.get("source_url"),
                    "text_matches_payload": ((doc.get("content") or {}).get("text") or "")
                    == (details.get("full_text") or ""),
                    "created_at_present": bool((doc.get("source") or {}).get("created_at")),
                    "unix_timestamp": (doc.get("source") or {}).get("raw_metadata", {}).get("unix_timestamp"),
                    "provenance_backfill": any(
                        (p or {}).get("run_id") == run_id for p in (doc.get("provenance") or [])
                    ),
                }
            )
        report["spot_check"] = checks
        report["status"] = "ok" if all(c["text_matches_payload"] for c in checks) else "check_failed"
    else:
        report["status"] = "dry_run"

    print(json.dumps(report, indent=2, default=str))
    client.close()
    return 0 if report["status"] in {"dry_run", "ok"} else 4


if __name__ == "__main__":
    raise SystemExit(main())