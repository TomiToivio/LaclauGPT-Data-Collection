"""Repair existing AI26 waiting_media handoffs without downloading media or using Allas.

Run with the existing AI26 MongoDB environment:
    python scripts/reconcile_ai26_text_handoffs.py --limit 1000
"""
from __future__ import annotations

import argparse
import json

from laclaugpt_data_collection.config import Settings
from laclaugpt_data_collection.storage.remote import MongoRecordStore


def reconcile(settings: Settings, *, limit: int) -> int:
    """Update only eligible AI26 handoff envelopes, using the canonical repair."""
    if not settings.ai26_text_only:
        raise ValueError("This repair is restricted to AI26")
    if limit < 1:
        raise ValueError("limit must be at least 1")
    if not settings.mongodb_uri:
        raise ValueError("LACLAUGPT_MONGODB_URI is required")
    store = MongoRecordStore(
        settings.mongodb_uri,
        settings.mongodb_database,
        settings.effective_mongodb_collection,
        "ai26",
    )
    return store.reconcile_waiting_media(collection_id="ai26", limit=limit)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=1000)
    args = parser.parse_args()
    repaired = reconcile(Settings(), limit=args.limit)
    print(json.dumps({"handoffs_reconciled": repaired, "limit": args.limit}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
