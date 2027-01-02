"""Add the ISO-8601 twin of ``source.created_at`` to records already in the store (#390).

``source.created_at`` is source text: RSS feeds emit RFC-2822 (``Wed, 16 Sep 2026 00:34:03 GMT``),
some APIs hand over epoch milliseconds, and a few historical rows carry strings that parse as
nothing at all. Measured on the live AI26 store (2026-12-15): 30 419 ISO, 5 472 non-ISO, 1 345
null of 37 236 records. Routing and recency gates read ``handoff.published_at``, which is always
ISO, so nothing silently broke — but every query that sorts or ``$max``es ``source.created_at``
mis-ranks, because the strings do not compare as dates.

The fix is additive and conservative:

* the raw string is never rewritten — it is source evidence;
* only ``source.created_at_iso`` is set, from the canonical ``parse_source_time`` parser;
* a value that does not parse is reported as ``unparsable`` and left alone: a date is never
  invented from an unrecognised string;
* a record whose raw value is null stays null;
* a dry run is the default; ``--apply`` is required to write.

Usage::

    python scripts/backfill_source_created_at_iso.py --mongodb-uri "$URI" --mongodb-database "$DB"
    python scripts/backfill_source_created_at_iso.py ... --apply --limit 50   # verify on a sample first
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from typing import Any
from collections.abc import Iterable

from laclaugpt_data_collection.realtime import parse_source_time

FIELD = "source.created_at_iso"


@dataclass(slots=True)
class Decision:
    url: str
    status: str
    raw: str = ""
    iso: str = ""
    reason: str = ""


def decide(record: dict) -> Decision:
    """What to do with one stored record's ``source.created_at``.

    Statuses: ``already_iso`` (a correct twin exists), ``would_set`` (the raw value parses),
    ``unparsable`` (it does not; left alone), ``null_source_time`` (nothing to derive),
    ``no_source_url`` (not a research record; skipped).
    """
    url = str(record.get("source_url") or "")
    if not url:
        return Decision(url, "no_source_url")
    source = record.get("source") or {}
    raw = source.get("created_at")
    if raw in (None, ""):
        return Decision(url, "null_source_time")
    raw_text = raw if isinstance(raw, str) else str(raw)
    parsed = parse_source_time(raw)
    if parsed is None:
        return Decision(url, "unparsable", raw=raw_text, reason="no parser recognises this value")
    iso = parsed.isoformat()
    existing = str(source.get("created_at_iso") or "").strip()
    if existing and existing == iso:
        return Decision(url, "already_iso", raw=raw_text, iso=iso)
    if existing and existing != iso:
        return Decision(url, "would_set", raw=raw_text, iso=iso, reason="existing twin disagrees with the parser")
    return Decision(url, "would_set", raw=raw_text, iso=iso)


def apply_payload(decision: Decision) -> dict[str, Any]:
    """The ``$set`` body: only the derived field, never the raw one."""
    return {FIELD: decision.iso}


def summarise(decisions: Iterable[Decision]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for decision in decisions:
        counts[decision.status] = counts.get(decision.status, 0) + 1
    return dict(sorted(counts.items()))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mongodb-uri", required=True)
    parser.add_argument("--mongodb-database", required=True)
    parser.add_argument("--collection", default="ai26__records")
    parser.add_argument(
        "--apply", action="store_true", help="write source.created_at_iso; without it nothing changes"
    )
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--limit", type=int, default=0, help="stop after N examined records")
    args = parser.parse_args(argv)

    try:
        from pymongo import MongoClient
    except ImportError:  # pragma: no cover - optional dependency
        print("pymongo is not installed; install the [distributed] extra", file=sys.stderr)
        return 2

    client = MongoClient(args.mongodb_uri, serverSelectionTimeoutMS=8000)
    collection = client[args.mongodb_database][args.collection]

    projection = {"source_url": 1, "source": 1}
    decisions: list[Decision] = []
    applied = 0
    for record in collection.find({}, projection):
        decision = decide(record)
        if decision.status == "would_set" and args.apply:
            collection.update_one({"_id": record["_id"]}, {"$set": apply_payload(decision)})
            applied += 1
        decisions.append(decision)
        if args.limit and len(decisions) >= args.limit:
            break

    report = {
        "collection": args.collection,
        "examined": len(decisions),
        "applied": applied,
        "dry_run": not args.apply,
        "statuses": summarise(decisions),
        "unparsable": sorted(
            {decision.raw for decision in decisions if decision.status == "unparsable"}
        ),
    }
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(
            f"examined {len(decisions)} · applied {applied} · dry_run {not args.apply} · "
            f"statuses {report['statuses']}"
        )
        if report["unparsable"]:
            print("unparsable raw values (left untouched):")
            for value in report["unparsable"][:20]:
                print(f"  {value!r}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
