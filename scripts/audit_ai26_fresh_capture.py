#!/usr/bin/env python3
"""Read-only evidence of fresh AI26 browser capture provenance (#502)."""
from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from typing import Any
from urllib.request import urlopen

from laclaugpt_data_collection.config import Settings


def fresh_pipeline(machine: str, since: str) -> list[dict[str, Any]]:
    return [
        {"$match": {"project_id": "ai26", "collection_id": "ai26"}},
        {"$unwind": "$provenance"},
        {"$match": {"provenance.metadata.machine": machine,
                    "provenance.captured_at": {"$gte": since}}},
        {"$group": {"_id": "$source_url", "entries": {"$sum": 1},
                    "pending": {"$sum": {"$cond": [
                        {"$ne": [{"$type": "$provenance.metadata.raw_capture_pending"}, "missing"]},
                        1, 0]}}}},
        {"$group": {"_id": None, "records": {"$sum": 1},
                    "entries": {"$sum": "$entries"}, "pending": {"$sum": "$pending"}}},
        {"$project": {"_id": 0}},
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--machine", required=True)
    parser.add_argument("--since", required=True, help="UTC collection-cycle start ISO timestamp")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    instant = datetime.fromisoformat(args.since.replace("Z", "+00:00"))
    if instant.tzinfo is None or instant > datetime.now(UTC):
        parser.error("since must be a non-future timezone-aware timestamp")
    since = instant.astimezone(UTC).isoformat()
    settings = Settings()
    if settings.project_id != "ai26" or not settings.mongodb_uri:
        parser.error("configured AI26 shared MongoDB required")
    from pymongo import MongoClient

    with urlopen(f"http://127.0.0.1:{args.port}/status", timeout=5) as response:
        status = json.load(response)
    fields = {key: status.get(key) for key in (
        "machine", "study", "object_store", "s3_bucket", "capture_media_inline", "active"
    )}
    distributed = status.get("distributed") or {}
    fields["distributed_enabled"] = distributed.get("enabled") is True
    valid = (fields["machine"] == args.machine and fields["study"] == "ai26"
             and fields["object_store"] == "disabled" and fields["s3_bucket"] == ""
             and fields["capture_media_inline"] is False and fields["active"] is True
             and fields["distributed_enabled"])
    with MongoClient(settings.mongodb_uri, serverSelectionTimeoutMS=5000) as client:
        collection = client[settings.mongodb_database]["ai26__records"]
        counts = next(iter(collection.aggregate(fresh_pipeline(args.machine, since))),
                      {"records": 0, "entries": 0, "pending": 0})
    print(json.dumps({"checked_at": datetime.now(UTC).isoformat(), "since": since,
                      "status": fields, "fresh": counts,
                      "passes_status_and_provenance": valid and counts["records"] > 0
                      and counts["pending"] == 0,
                      "scheduler_and_genuine_browser_capture_require_separate_confirmation": True}))
    return 0 if valid and counts["records"] > 0 and counts["pending"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
