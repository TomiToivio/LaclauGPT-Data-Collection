#!/usr/bin/env python3
"""Read-only aggregate collection contract audit (AI26/FI27 only).

No raw records, source URLs, identifiers or credentials are printed.
"""
from __future__ import annotations

import argparse
import json
import os
from typing import Any

FIELDS = (
    "source_url",
    "source_native_ids",
    "source.platform",
    # These three live inside `source` in the canonical record (see models.SourceSection).
    # Audited as bare paths they matched nothing and the report said 100% missing for fields that
    # are populated on 2 756 / 2 615 / 2 602 records -- a false alarm that made the whole audit
    # look like a contract failure.
    "source.source_type",
    "source.created_at",
    "source.collected_at",
    "provenance.captured_at",
    "raw_capture.payload",
    "source.collector",
    "source.collection_method",
)


def empty(field: str) -> dict[str, Any]:
    value = f"${field}"
    return {"$in": [{"$ifNull": [value, None]}, [None, "", [], {}]]}


def audit(collection: Any) -> dict[str, Any]:
    """Two server-side aggregate queries, bounded and free of record-level output."""
    group: dict[str, Any] = {"_id": None, "total": {"$sum": 1}}
    for field in FIELDS:
        group[field.replace(".", "_")] = {"$sum": {"$cond": [empty(field), 1, 0]}}
    counts = list(collection.aggregate([{"$group": group}], maxTimeMS=30000))
    summary = counts[0] if counts else {"total": 0}
    missing = {field: summary.get(field.replace(".", "_"), 0) for field in FIELDS}
    duplicates = list(collection.aggregate([
        {"$match": {"source_url": {"$type": "string", "$ne": ""}}},
        {"$group": {"_id": {
            "url": "$source_url", "project": "$project_id", "collection": "$collection_id",
        }, "count": {"$sum": 1}}},
        {"$match": {"count": {"$gt": 1}}},
        {"$group": {"_id": None, "groups": {"$sum": 1},
                    "excess_records": {"$sum": {"$subtract": ["$count", 1]}}}},
    ], maxTimeMS=30000, allowDiskUse=True))
    dup = duplicates[0] if duplicates else {}
    return {"total": summary["total"], "missing_or_empty": missing,
            "duplicate_routing_groups": dup.get("groups", 0),
            "excess_duplicate_records": dup.get("excess_records", 0)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", choices=("ai26", "fi27", "both"), default="both")
    args = parser.parse_args(argv)
    uri = os.getenv("LACLAUGPT_MONGODB_URI") or os.getenv("MONGODB_URI")
    if not uri:
        print(json.dumps({"error": "mongodb_not_configured"}))
        return 1
    try:
        from pymongo import MongoClient

        with MongoClient(uri, serverSelectionTimeoutMS=5000, socketTimeoutMS=35000) as client:
            database = client[os.getenv("LACLAUGPT_MONGODB_DATABASE", "laclaugpt")]
            names = set(database.list_collection_names())
            projects = ("ai26", "fi27") if args.project == "both" else (args.project,)
            results = {}
            for project in projects:
                name = f"{project}__records"
                if name not in names:
                    results[project] = {"error": "collection_missing"}
                    continue
                try:
                    results[project] = audit(database[name])
                except Exception as exc:
                    results[project] = {"error": type(exc).__name__}
    except Exception as exc:
        print(json.dumps({"error": type(exc).__name__}))
        return 1
    print(json.dumps(results, indent=2))
    return int(any("error" in result for result in results.values()))


if __name__ == "__main__":
    raise SystemExit(main())
