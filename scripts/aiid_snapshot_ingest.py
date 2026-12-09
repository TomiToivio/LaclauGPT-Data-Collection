#!/usr/bin/env python
"""Ingest one AI Incident Database snapshot into JSONL plus a provenance manifest.

Usage::

    python scripts/aiid_snapshot_ingest.py \
        --snapshot-dir ~/data/aiid-snapshots/mongodump_full_snapshot \
        --snapshot-id 20261207100658 \
        --out data/aiid/20261207100658

The download step is deliberately separate: this script reads a snapshot that is already on disk, so an
ingest can be re-run, diffed and audited without touching the network. Fetch a dump by hand from
https://incidentdatabase.ai/research/snapshots/ (weekly, public bucket) and record its sha256 in the manifest.

The API is not used: ``incidentdatabase.ai/api/graphql`` refuses every client outside their own domains by
design, and working around that would be circumventing an access control.

Two decisions this script makes visible rather than silent:

* ``--include-text`` stores each publisher's article. Off by default, because that text belongs to the
  publisher, not to the Responsible AI Collaborative and not to us; when on, every record says so.
* An incident's description is the AIID editor's summary, and its deployer/developer/harmed-party fields are
  allegations. Both are recorded with that status so no downstream claim can quietly harden them into findings.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from laclaugpt_data_collection.collectors.aiid import load_snapshot, snapshot_manifest
from laclaugpt_data_collection.interchange import write_jsonl


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--snapshot-dir", required=True, help="extracted backup-* directory (contains aiidprod/)")
    parser.add_argument("--snapshot-id", required=True, help="timestamp from the dump filename, e.g. 20261207100658")
    parser.add_argument("--out", required=True, help="output directory for records and manifest")
    parser.add_argument("--include-text", action="store_true", help="store publisher article text (default: metadata only)")
    parser.add_argument("--limit", type=int, default=None, help="cap records per kind, for a smoke run")
    parser.add_argument("--kinds", default="incident,report", help="comma-separated: incident,report")
    args = parser.parse_args(argv)

    snapshot_dir = Path(args.snapshot_dir).expanduser()
    if not snapshot_dir.is_dir():
        print(f"snapshot directory not found: {snapshot_dir}", file=sys.stderr)
        return 2

    kinds = tuple(k.strip() for k in args.kinds.split(",") if k.strip())
    outcome = load_snapshot(
        snapshot_dir,
        snapshot_id=args.snapshot_id,
        include_text=args.include_text,
        limit=args.limit,
        kinds=kinds,
    )

    out_dir = Path(args.out).expanduser()
    out_dir.mkdir(parents=True, exist_ok=True)
    write_jsonl(out_dir / "records.jsonl", outcome["records"])

    manifest = {
        "source": "AI Incident Database (AIID)",
        "snapshot_id": args.snapshot_id,
        "snapshot_index_url": "https://incidentdatabase.ai/research/snapshots/",
        "citation": (
            "McGregor, S. (2021) Preventing Repeated Real World AI Failures by Cataloging Incidents: "
            "The AI Incident Database. IAAI-21."
        ),
        "include_text": bool(args.include_text),
        "counts": outcome["counts"],
        "warnings": outcome["warnings"],
        "collections": snapshot_manifest(snapshot_dir, hash_files=False)["collections"],
        "notes": [
            "Incident descriptions are AIID editor summaries, not findings; deployer/developer/harmed-party "
            "fields are allegations.",
            "Report text, when stored, is the publisher's and carries its own licence.",
        ],
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    counts = outcome["counts"]
    print(
        f"{counts['incidents']} incidents, {counts['reports']} reports "
        f"({counts['with_full_text']} with full text) → {out_dir}",
        file=sys.stderr,
    )
    for warning in outcome["warnings"][:5]:
        print(f"  warning: {warning}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
