#!/usr/bin/env python3
"""Merge one study's canonical records into another study, without deleting anything.

FI27 is retired into AI26 as the Finnish parliamentary arena (issues #651, #629): one
active study, one shared codebook, but the historical provenance has to survive. This
tool copies documents from ``<source>__records`` into ``<target>__records`` and leaves
the source collection untouched, so rollback is "delete the documents carrying this
merge_run id" rather than a restore.

Every copied document keeps its identity and history:

* ``project_id`` / ``collection_id`` become the target study;
* ``merge`` records the source study, source collection, original ``_id`` and run id;
* the original project/collection ids are also written into ``source.raw_metadata``
  as ``legacy_project_id`` / ``legacy_collection_id``;
* a ``merge`` provenance entry is appended, so the record shows who moved it and when.

Idempotent: a document already carrying the same ``merge.source_document_id`` is
skipped, and so is a document whose canonical ``source_url`` already exists in the
target (the FI27 feed rows can overlap AI26's own web/RSS rows).

Dry-run is the default. ``--apply`` writes and prints a JSON report.

Usage:
    merge_study_records.sh --database laclaugpt --from fi27 --to ai26           # dry run
    merge_study_records.sh --database laclaugpt --from fi27 --to ai26 --apply   # write
"""

from __future__ import annotations

import argparse
import json
import os
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

TOOL = "merge-study-records/1"


def merged_payload(
    doc: dict[str, Any],
    *,
    target: str,
    run_id: str,
    merged_at: str | None = None,
) -> dict[str, Any]:
    """Return the target-study copy of ``doc``. Pure function, no I/O."""
    merged_at = merged_at or datetime.now(UTC).isoformat()
    source_study = str(doc.get("project_id") or doc.get("collection_id") or "")
    source_collection = str(doc.get("collection_id") or source_study)
    payload = {k: v for k, v in doc.items() if k != "_id"}
    payload["project_id"] = target
    payload["collection_id"] = target
    source = dict(payload.get("source") or {})
    raw = dict(source.get("raw_metadata") or {})
    raw.setdefault("legacy_project_id", source_study)
    raw.setdefault("legacy_collection_id", source_collection)
    source["raw_metadata"] = raw
    payload["source"] = source
    payload["merge"] = {
        "target_study": target,
        "source_study": source_study,
        "source_collection": f"{source_study}__records",
        "source_document_id": str(doc.get("_id")),
        "merged_at": merged_at,
        "run_id": run_id,
        "tool": TOOL,
    }
    provenance = list(payload.get("provenance") or [])
    provenance.append(
        {
            "stage": "merge",
            "collector": "merge-study-records",
            "collector_version": "1",
            "module": "merge-study-records",
            "module_version": "1",
            "method": "copy-between-collections",
            "captured_at": merged_at,
            "created_at": None,
            "provenance_id": "",
            "capture_id": "",
            "run_id": run_id,
            "git_commit": "",
            "model": None,
            "model_version": None,
            "visited_url": payload.get("source_url"),
            "metadata": {
                "source_study": source_study,
                "source_collection": f"{source_study}__records",
            },
        }
    )
    payload["provenance"] = provenance
    return payload


def load_existing(target_collection, source_ids, urls, *, target: str = "ai26", chunk: int = 500):
    """Two batched queries instead of one per document (25k-doc targets)."""
    merged: set[str] = set()
    present: set[str] = set()
    ids = list(source_ids)
    for start in range(0, len(ids), chunk):
        batch = ids[start : start + chunk]
        for doc in target_collection.find(
            {"merge.source_document_id": {"$in": batch}}, {"merge.source_document_id": 1}
        ):
            merged.add(str((doc.get("merge") or {}).get("source_document_id")))
    for start in range(0, len(urls), chunk):
        batch = [u for u in urls[start : start + chunk] if u]
        if not batch:
            continue
        for doc in target_collection.find(
            {"source_url": {"$in": batch}, "collection_id": target}, {"source_url": 1}
        ):
            present.add(str(doc.get("source_url")))
    return merged, present


def plan(
    documents: Iterable[dict[str, Any]],
    *,
    target_collection,
    target: str,
    run_id: str,
    existing: tuple[set[str], set[str]] | None = None,
) -> dict[str, Any]:
    """Decide, per document, whether to copy. Pure except for the read-only lookups."""
    documents = list(documents)
    if existing is None:
        merged_ids = {str(d.get("_id")) for d in documents}
        urls = [d.get("source_url") for d in documents]
        try:
            existing = load_existing(target_collection, merged_ids, urls, target=target)
        except AttributeError:  # test double without find(); fall back to find_one
            existing = None
    merged_set, url_set = existing if existing else (set(), set())
    counts = {"scanned": 0, "insert": 0, "skip_already_merged": 0, "skip_url_present": 0}
    to_insert: list[dict[str, Any]] = []
    for doc in documents:
        counts["scanned"] += 1
        source_id = str(doc.get("_id"))
        if existing is not None:
            if source_id in merged_set:
                counts["skip_already_merged"] += 1
                continue
            url = doc.get("source_url")
            if url and url in url_set:
                counts["skip_url_present"] += 1
                continue
        else:
            if target_collection.find_one({"merge.source_document_id": source_id}, {"_id": 1}):
                counts["skip_already_merged"] += 1
                continue
            url = doc.get("source_url")
            if url and target_collection.find_one(
                {"source_url": url, "collection_id": target}, {"_id": 1}
            ):
                counts["skip_url_present"] += 1
                continue
        payload = merged_payload(doc, target=target, run_id=run_id)
        to_insert.append(payload)
        counts["insert"] += 1
    return {"counts": counts, "documents": to_insert}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uri", default=os.environ.get("LACLAUGPT_MONGODB_URI"))
    parser.add_argument("--database", default=os.environ.get("LACLAUGPT_MONGODB_DATABASE"))
    parser.add_argument("--from", dest="source", required=True, help="source study id, e.g. fi27")
    parser.add_argument("--to", dest="target", required=True, help="target study id, e.g. ai26")
    parser.add_argument("--apply", action="store_true", help="write; the default is a dry run")
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--limit", type=int, default=0, help="optional cap for a rehearsal")
    args = parser.parse_args(argv)

    if not args.uri or not args.database:
        raise SystemExit(
            "set LACLAUGPT_MONGODB_URI and LACLAUGPT_MONGODB_DATABASE, or pass --uri/--database"
        )
    from pymongo import MongoClient

    run_id = (
        args.run_id or f"merge-{args.source}-into-{args.target}-{datetime.now(UTC):%Y%m%dT%H%M%SZ}"
    )
    client = MongoClient(args.uri, serverSelectionTimeoutMS=15000)
    db = client[args.database]
    source_collection = db[f"{args.source}__records"]
    target_collection = db[f"{args.target}__records"]

    cursor = source_collection.find({})
    if args.limit:
        cursor = cursor.limit(args.limit)
    result = plan(cursor, target_collection=target_collection, target=args.target, run_id=run_id)

    report: dict[str, Any] = {
        "tool": TOOL,
        "run_id": run_id,
        "source": f"{args.source}__records",
        "target": f"{args.target}__records",
        "database": args.database,
        "applied": bool(args.apply),
        "counts": result["counts"],
        "source_total": source_collection.estimated_document_count(),
        "target_total_before": target_collection.estimated_document_count(),
    }
    if args.apply and result["documents"]:
        inserted = target_collection.insert_many(result["documents"], ordered=False)
        report["inserted_ids"] = [str(i) for i in inserted.inserted_ids]
        report["target_total_after"] = target_collection.estimated_document_count()
        report["verify"] = {
            "merged_marked": target_collection.count_documents({"merge.run_id": run_id})
        }
    elif not args.apply:
        report["plan"] = [
            {
                "source_document_id": d["merge"]["source_document_id"],
                "source_url": d.get("source_url"),
                "merge_marked": True,
            }
            for d in result["documents"][:20]
        ]
        report["plan_truncated"] = len(result["documents"]) > 20
    print(json.dumps(report, indent=2, default=str))
    client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
