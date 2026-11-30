#!/usr/bin/env python3
"""Recompute a stored handoff that contradicts the record's own publication date (#508).

A record can carry a perfectly good `source.created_at` and still be labelled
`missing_source_publication_time`, because `handoff` is derived once at ingestion and nothing revisits
it. Measured on the AI26 store: **55 records** are in that state, and three of them are dated inside the
study window — collected, dated, stored evidence that the corpus cannot see because a cached field says
the opposite.

This script recomputes the handoff from the record itself. It fetches nothing: the date is already on the
record, so a repair that re-reads pages would be doing network work to learn something it already knows,
and would overwrite a stored date with whatever the publisher serves today.

    python scripts/reconcile_ai26_handoff_drift.py                  # dry run
    python scripts/reconcile_ai26_handoff_drift.py --apply           # write
    python scripts/reconcile_ai26_handoff_drift.py --apply --limit 5 # bounded

The previous handoff is kept under `source.raw_metadata.handoff_drift_previous`, so a run can be
reversed without a database backup. Only the `handoff` section is written; the date, text and provenance
are untouched.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from laclaugpt_data_collection.handoff import build_handoff  # noqa: E402

#: The contradiction: the stored handoff claims there is no date, and the record has one.
DRIFT = {
    "project_id": "ai26",
    "handoff.reason": "missing_source_publication_time",
    "source.created_at": {"$nin": [None, ""]},
}


def _client():
    from pymongo import MongoClient

    uri, database = (
        os.environ.get("LACLAUGPT_MONGODB_URI"),
        os.environ.get("LACLAUGPT_MONGODB_DATABASE"),
    )
    if not uri or not database:
        raise SystemExit("LACLAUGPT_MONGODB_URI and LACLAUGPT_MONGODB_DATABASE must be set")
    return MongoClient(uri), database


def decide(document: dict[str, Any]) -> dict[str, Any]:
    """What this record's handoff should be, given the date it already carries."""
    payload = {key: value for key, value in document.items() if key != "_id"}
    payload.setdefault("collection_id", "ai26")
    stored = document.get("handoff") or {}
    fresh = build_handoff(payload, project_id="ai26")
    changed = (fresh.get("status"), fresh.get("reason")) != (
        stored.get("status"),
        stored.get("reason"),
    )
    return {
        "id": str(document.get("_id")),
        "source_url": document.get("source_url", ""),
        "stored": {
            "status": stored.get("status"),
            "reason": stored.get("reason"),
            "published_at": stored.get("published_at"),
        },
        "fresh": {
            "status": fresh.get("status"),
            "reason": fresh.get("reason"),
            "published_at": fresh.get("published_at"),
        },
        "changed": changed,
        "_handoff": fresh,
    }


def apply_one(collection, document: dict[str, Any], decision: dict[str, Any], now: str) -> bool:
    previous = {
        **decision["stored"],
        "reconciled_at": now,
        "source_created_at": (document.get("source") or {}).get("created_at"),
    }
    collection.update_one(
        {"_id": document["_id"]},
        {
            "$set": {
                "handoff": decision["_handoff"],
                "source.raw_metadata.handoff_drift_previous": previous,
            }
        },
    )
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="write the reconciled handoffs")
    parser.add_argument("--limit", type=int, default=500)
    parser.add_argument("--review-dir", help="optional directory for a JSONL decision log")
    args = parser.parse_args(argv)

    client, database = _client()
    collection = client[database]["ai26__records"]
    now = datetime.now(UTC).isoformat(timespec="seconds")

    log = None
    if args.review_dir:
        Path(args.review_dir).mkdir(parents=True, exist_ok=True)
        log = open(Path(args.review_dir) / "handoff_drift.jsonl", "a", encoding="utf-8")  # noqa: SIM115

    counts = {"examined": 0, "changed": 0, "unchanged": 0, "written": 0}
    try:
        for document in collection.find(DRIFT).limit(args.limit):
            counts["examined"] += 1
            decision = decide(document)
            if not decision["changed"]:
                # The recompute agrees with the store: the reason is truthful, whatever it says.
                counts["unchanged"] += 1
            else:
                counts["changed"] += 1
                if args.apply:
                    apply_one(collection, document, decision, now)
                    counts["written"] += 1
            if log is not None:
                log.write(
                    json.dumps(
                        {k: v for k, v in decision.items() if k != "_handoff"}, ensure_ascii=False
                    )
                    + "\n"
                )
    finally:
        if log is not None:
            log.close()

    print(json.dumps({"apply": args.apply, **counts}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
