"""How much of a local-only host's corpus is missing from the shared database (#494).

A capture service started on a local-only profile keeps every record in its own store: the JSONL is the
recovery source, and nothing uploads it. That is a legitimate configuration — it is how this workstation's
profile is written — but it makes "this source produced nothing" and "this host has been capturing into a
drawer for a month" look identical in the shared store. This module makes the difference a number.

It is a **measurement**, not a sync: it reads the local normalised JSONL and the shared collection, compares
canonical identities, and reports totals, overlap and the missing set. Nothing is written to MongoDB and no
record content is printed — only counts and, on request, a list of the identities that need syncing, which the
caller decides what to do with.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any
from collections.abc import Iterable, Mapping

from .models import canonicalize_source_url

__all__ = ["compare", "load_local_identities", "render_markdown"]


def load_local_identities(jsonl_dir: str | Path) -> tuple[set[str], int]:
    """Distinct canonical identities in the local normalised files, and how many lines were read."""
    identities: set[str] = set()
    lines = 0
    for path in sorted(Path(jsonl_dir).glob("*.jsonl")):
        with path.open(encoding="utf-8") as handle:
            for raw in handle:
                raw = raw.strip()
                if not raw:
                    continue
                lines += 1
                try:
                    record = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                url = record.get("source_url")
                if isinstance(url, str) and url:
                    identities.add(canonicalize_source_url(url))
    return identities, lines


def shared_identities(records: Iterable[Mapping[str, Any]], project_id: str = "ai26") -> set[str]:
    """Distinct canonical identities already in the shared store."""
    identities: set[str] = set()
    for record in records:
        if project_id and record.get("project_id") not in (None, project_id):
            continue
        url = record.get("source_url")
        if isinstance(url, str) and url:
            identities.add(canonicalize_source_url(url))
    return identities


def compare(
    local: set[str], shared: set[str], *, local_lines: int = 0, store: str = ""
) -> dict[str, Any]:
    """Totals, overlap and the gap, with the gap's share of the host's corpus stated explicitly."""
    missing = local - shared
    return {
        "local_lines": local_lines,
        "local_identities": len(local),
        "shared_identities": len(shared),
        "present_in_both": len(local & shared),
        "missing_from_shared": len(missing),
        "missing_share": round(len(missing) / len(local), 4) if local else 0.0,
        "shared_only": len(shared - local),
        "store": store,
    }


def render_markdown(report: Mapping[str, Any], host: str = "") -> str:
    rows = [
        ("host", host or "(unlabelled)"),
        ("local JSONL lines read", report["local_lines"]),
        ("distinct local identities", report["local_identities"]),
        ("distinct identities in the shared store", report["shared_identities"]),
        ("present in both", report["present_in_both"]),
        ("**missing from the shared store**", report["missing_from_shared"]),
        ("share of this host's corpus missing", f"{report['missing_share']:.1%}"),
        ("in the shared store but not local", report["shared_only"]),
    ]
    lines = ["| | |", "| --- | --- |", *(f"| {key} | {value} |" for key, value in rows)]
    if report["missing_from_shared"]:
        lines += [
            "",
            "A local-only host is not an empty source: its records exist and need a deliberate sync. "
            "The gap above is the size of that decision.",
        ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--jsonl-dir", required=True, help="directory holding the host's normalised JSONL"
    )
    parser.add_argument("--mongodb-uri", required=True)
    parser.add_argument("--mongodb-database", required=True)
    parser.add_argument("--mongodb-collection", default="ai26__records")
    parser.add_argument("--project", default="ai26")
    parser.add_argument("--host", default="")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    try:
        from pymongo import MongoClient
    except ImportError:  # pragma: no cover - optional dependency
        print("pymongo is not installed; install the [distributed] extra", file=sys.stderr)
        return 2

    local, lines = load_local_identities(args.jsonl_dir)
    client = MongoClient(args.mongodb_uri, serverSelectionTimeoutMS=8000)
    cursor = client[args.mongodb_database][args.mongodb_collection].find(
        {"project_id": args.project}, {"source_url": 1, "project_id": 1, "_id": 0}
    )
    report = compare(
        local,
        shared_identities(cursor, args.project),
        local_lines=lines,
        store=f"{args.mongodb_database}/{args.mongodb_collection}",
    )

    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0
    print(render_markdown(report, args.host))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
