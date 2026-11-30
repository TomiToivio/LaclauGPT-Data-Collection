"""Give the #508 statements the publication time that already exists for them.

The backfill stored the text and dropped the dates. Every one of those records is therefore present but
ineligible — `analysis_eligibility()` refuses a record whose source publication time is unknown, and it is right
to: a statement without a date cannot be placed in a period, compared with a baseline, or counted in a window.

The dates are not missing from the world, only from the records: the issue states one per target. This script
copies that date onto the record, and refuses to do it silently:

* only a record whose publication time is genuinely absent is touched — a record that already has a date keeps
  it, whatever the manifest says;
* the record gains provenance naming the date's origin, so a later audit can tell a scraped date from a
  transcribed one;
* a dry run is the default; ``--apply`` is required to write.

It never invents a date. A target with no date in the manifest is reported as ``no_manifest_date`` and left
alone.
"""

from __future__ import annotations

import argparse
import json
import sys
import tomllib
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any, Iterable

from laclaugpt_data_collection.models import canonicalize_source_url
from laclaugpt_data_collection.realtime import source_publication_time

ORIGIN = "issue_508_manifest"


@dataclass(slots=True)
class Decision:
    url: str
    status: str
    date: str = ""
    eligible_before: str = ""
    eligible_after: str = ""
    reason: str = ""


def load_manifest(path: str) -> dict[str, dict[str, Any]]:
    """Manifest rows keyed by canonical URL, so matching does not depend on a trailing slash."""
    payload = tomllib.loads(open(path, encoding="utf-8").read())
    rows: dict[str, dict[str, Any]] = {}
    for row in payload.get("statement", []) or []:
        url = str(row.get("url") or "").strip()
        date = str(row.get("date") or "").strip()
        if url and date:
            rows[canonicalize_source_url(url)] = {
                "date": date,
                "section": str(row.get("section") or ""),
            }
    return rows


def _iso_day(value: str) -> str:
    datetime.strptime(value, "%Y-%m-%d")  # refuse anything that is not a date
    return value


def decide(record: dict, manifest: dict[str, dict[str, Any]]) -> Decision:
    """What to do with one stored record: it already has a date, it can be given one, or it cannot."""
    url = str(record.get("source_url") or "")
    key = canonicalize_source_url(url)
    existing = source_publication_time(record)
    if existing is not None:
        return Decision(
            url, "already_dated", existing.date().isoformat(), "eligible" if existing else ""
        )
    row = manifest.get(key)
    if row is None:
        return Decision(url, "no_manifest_date", "", "missing_source_publication_time")
    date = _iso_day(row["date"])
    return Decision(url, "would_set", date, "missing_source_publication_time", "eligible")


def apply_date(record: dict, date: str) -> dict[str, Any]:
    """The `$set` payload that gives the record its publication time and says where it came from."""
    published = f"{date}T00:00:00+00:00"
    return {
        "source.created_at": published,
        "provenance": [
            *list(record.get("provenance") or []),
            {
                "stage": "backfill",
                "metadata": {
                    "publication_time_source": ORIGIN,
                    "publication_time_value": published,
                    "note": (
                        "publication date transcribed from the issue's statement manifest, not scraped from the "
                        "page; it is date-only, so the time of day is midnight UTC and carries no timezone meaning"
                    ),
                },
            },
        ],
    }


def summarise(decisions: Iterable[Decision]) -> dict[str, Any]:
    counts: dict[str, int] = {}
    for decision in decisions:
        counts[decision.status] = counts.get(decision.status, 0) + 1
    return dict(sorted(counts.items()))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--mongodb-uri", required=True)
    parser.add_argument("--mongodb-database", required=True)
    parser.add_argument("--collection", default="ai26__records")
    parser.add_argument("--project", default="ai26")
    parser.add_argument(
        "--apply", action="store_true", help="write the dates; without it nothing changes"
    )
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args(argv)

    try:
        from pymongo import MongoClient
    except ImportError:  # pragma: no cover - optional dependency
        print("pymongo is not installed; install the [distributed] extra", file=sys.stderr)
        return 2

    manifest = load_manifest(args.manifest)
    client = MongoClient(args.mongodb_uri, serverSelectionTimeoutMS=8000)
    collection = client[args.mongodb_database][args.collection]

    projection = {"source_url": 1, "source": 1, "published_at": 1, "provenance": 1}
    decisions: list[Decision] = []
    applied = 0
    for record in collection.find({"project_id": args.project}, projection):
        url = str(record.get("source_url") or "")
        if canonicalize_source_url(url) not in manifest:
            continue
        decision = decide(record, manifest)
        if decision.status == "would_set" and args.apply:
            collection.update_one(
                {"_id": record["_id"]}, {"$set": apply_date(record, decision.date)}
            )
            applied += 1
        decisions.append(decision)
        if args.limit and len(decisions) >= args.limit:
            break

    report = {
        "targets_in_manifest": len(manifest),
        "records_matched": len(decisions),
        "applied": applied,
        "dry_run": not args.apply,
        "statuses": summarise(decisions),
        "rows": [asdict(decision) for decision in decisions],
    }
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(
            f"manifest targets {len(manifest)} · records matched {len(decisions)} · applied {applied}"
        )
        print("statuses:", report["statuses"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
