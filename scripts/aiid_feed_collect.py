#!/usr/bin/env python
"""Collect the AI Incident Database's recent reports from its RSS feed.

Usage::

    python scripts/aiid_feed_collect.py --out data/aiid/feed-2026-12-09
    python scripts/aiid_feed_collect.py --out data/aiid/feed-2026-12-09 --max-items 100

The feed is the first thing to collect and the snapshot is the second, for reasons that are about the
objects and not about convenience:

* the feed is one unauthenticated request that returns the **100 most recent reports**, each dated by its
  publication day, so a daily or weekly run costs nothing and a gap is visible;
* the weekly snapshot (`scripts/aiid_snapshot_ingest.py`) is the **complete** corpus — 1,869 incidents,
  7,583 reports, 2,990 classifications as of 2026-12-07 — and is what a cited count must be based on;
* the two are not interchangeable: a feed record is one report with an editor's note, a snapshot record can
  be an incident (a cluster of reports) or a report, and only the snapshot knows the classifications.

Neither path uses the GraphQL API: ``incidentdatabase.ai/api/graphql`` refuses every client outside their
own domains by design, and working around that would be circumventing an access control.

What the stored text is: the feed item's ``description`` is the **AIID editor's note** about the report
(sometimes a safety note about what was withheld), never the publisher's article. Every record says so in
``source.raw_metadata.text_source``, and the publisher's own URL is the record's identity.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from laclaugpt_data_collection.collectors.aiid import FEED_URL, AIIDFeedCollector
from laclaugpt_data_collection.interchange import write_jsonl


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--out", required=True, help="output directory for records and manifest")
    parser.add_argument("--feed-url", default=FEED_URL, help=f"feed to read (default: {FEED_URL})")
    parser.add_argument(
        "--max-items", type=int, default=100, help="bound the window (default: 100)"
    )
    args = parser.parse_args(argv)

    outcome = AIIDFeedCollector(args.feed_url, max_items=args.max_items).collect()

    out_dir = Path(args.out).expanduser()
    out_dir.mkdir(parents=True, exist_ok=True)
    write_jsonl(out_dir / "records.jsonl", outcome.records)

    manifest = {
        "source": "AI Incident Database (AIID) — RSS feed",
        "feed_url": args.feed_url,
        "feed_last_build": (
            outcome.records[0].source.raw_metadata.get("aiid_feed_last_build", "")
            if outcome.records
            else ""
        ),
        "citation": (
            "McGregor, S. (2021) Preventing Repeated Real World AI Failures by Cataloging Incidents: "
            "The AI Incident Database. IAAI-21."
        ),
        "counts": {
            "items_seen": outcome.raw_items_seen,
            "records": len(outcome.records),
            "with_citation": sum(
                1 for r in outcome.records if r.source.raw_metadata.get("citation_url")
            ),
            "with_editor_note": sum(
                1
                for r in outcome.records
                if r.source.raw_metadata.get("text_completeness") == "editor_note"
            ),
        },
        "warnings": outcome.warnings,
        "notes": [
            "A feed record is one report. Incidents and classifications exist only in the snapshot.",
            "The stored text is the AIID editor's note about the report, not the publisher's article.",
            "The record's identity is the publisher's URL; the report UUID and the numeric incident and "
            "report ids are kept as native ids.",
        ],
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    print(f"{len(outcome.records)} reports → {out_dir}", file=sys.stderr)
    for warning in outcome.warnings[:5]:
        print(f"  warning: {warning}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
