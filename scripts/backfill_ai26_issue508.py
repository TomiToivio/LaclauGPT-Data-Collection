#!/usr/bin/env python3
"""Explicit, text-only AI26 statement backfill; dry plan by default."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from laclaugpt_data_collection.config import Settings
from laclaugpt_data_collection.distributed_capture import DistributedCaptureSink
from laclaugpt_data_collection.handoff import build_handoff
from laclaugpt_data_collection.models import CanonicalRecord, CollectionProvenance
from laclaugpt_data_collection.web_fetch import fetch_web_child


def run_target(row: dict[str, Any], sink: DistributedCaptureSink | None, *, fetch: bool, approvals: dict[str, str] | None = None,
               review_dir: Path | None = None) -> dict[str, Any]:
    result = {"target": row["url"], "status": "planned"}
    if not fetch:
        return result
    if row["kind"] != "article":
        return result | {"status": "unavailable", "reason": "requires_" + row["kind"]}
    parent = CanonicalRecord(source_url=row["url"])
    outcome = fetch_web_child(row["url"], parent, arena=row["arena"])
    record = outcome.record
    if record is None or not (record.content.text or "").strip() or record.content.media_references:
        return result | {"status": "unavailable", "reason": outcome.error or "no_source_text"}
    record.provenance.append(CollectionProvenance(
        module="issue508-explicit-backfill", visited_url=row["url"],
        metadata={"collection_id": "ai26", "arena": row["arena"], "issue": 508,
                  "manifest_attribution": row["attribution"], "manifest_title": row["title"],
                  "coverage": "web_page_text_unverified"},
    ))
    digest = hashlib.sha256((record.content.text or "").encode()).hexdigest()
    result["text_sha256"] = digest
    if review_dir is not None:
        review_dir.mkdir(parents=True, exist_ok=True)
        (review_dir / f"{digest}.txt").write_text(record.content.text or "", encoding="utf-8")
    payload = record.model_dump(mode="json") | {"collection_id": "ai26", "arena": row["arena"]}
    handoff = build_handoff(payload, project_id="ai26")
    result |= {"canonical_url": record.source_url, "published_at": handoff["published_at"],
               "text_chars": len(record.content.text or ""), "handoff": handoff["status"],
               "handoff_reason": handoff["reason"], "status": "fetched_needs_review"}
    if sink is not None:
        if sink.records.contains(record.source_url, collection_id="ai26"):
            return result | {"status": "already_present_needs_completeness_review"}
        if (approvals or {}).get(row["url"]) != digest:
            return result | {"status": "unavailable", "reason": "source_text_requires_review"}
        record.provenance[-1].metadata["coverage"] = "operator_reviewed_source_text"
        payload = record.model_dump(mode="json") | {"collection_id": "ai26", "arena": row["arena"]}
        saved, created = sink.ingest_with_status(payload)
        return result | {"canonical_url": saved.source_url,
                         "status": "ingested" if created else "already_present"}
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path,
                        default=Path("configs/studies/ai26.issue508.statements.json"))
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--apply", action="store_true",
                        help="Write only approved source text to shared MongoDB; never overwrite intentionally")
    parser.add_argument("--approvals", type=Path, help="JSON mapping target URL to reviewed text SHA-256")
    parser.add_argument("--review-dir", type=Path, help="Ignored private directory for fetched text review")
    args = parser.parse_args()
    sink = None
    if args.apply:
        settings = Settings()
        if settings.project_id != "ai26" or not settings.ai26_text_only or not settings.mongodb_uri:
            parser.error("AI26 text-only shared MongoDB settings required")
        sink = DistributedCaptureSink(settings)
    approvals = json.loads(args.approvals.read_text()) if args.approvals else {}
    rows = json.loads(args.manifest.read_text(encoding="utf-8"))
    for row in rows:
        print(json.dumps(run_target(row, sink, fetch=args.fetch or args.apply, approvals=approvals, review_dir=args.review_dir), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
