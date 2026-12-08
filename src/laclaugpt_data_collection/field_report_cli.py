"""Write one versioned AI26/FI27 field report into MongoDB (issue #629).

The contract in :mod:`laclaugpt_data_collection.field_reports` says what a report
is; this is the single write path, so a scheduled run and a human submission
cannot diverge. A run writes the report body as JSON, this tool validates it,
derives the report id from the report itself (never from the caller), upserts it,
then reads the stored document back and re-validates it — because "the write
returned" is not evidence that a consumer can read what was written.

    laclaugpt-field-report --input report.json --dry-run
    LACLAUGPT_MONGODB_URI=... laclaugpt-field-report --input report.json

``--dry-run`` is offline: it validates and prints the identity and destination
without opening a connection. Exit codes: 0 written or dry-run, 2 input/config
refused, 3 stored document failed its read-back (a real defect, not a retry).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from .field_reports import (
    DEFAULT_COLLECTION,
    FieldReport,
    compute_report_id,
    save_field_report,
    validate_document,
)


def build_report(payload: Mapping[str, Any]) -> FieldReport:
    """Validate ``payload`` and derive its identity from its own content.

    A caller may omit ``report_id`` and have it derived, or supply the derived
    value. It may not supply a different one: a report that claims an identity
    other than the one it computes would be able to overwrite another day's
    document, which is exactly what the content-derived id exists to prevent.
    """
    data: dict[str, Any] = dict(payload)

    for field in ("task_id", "report_date", "author", "studies"):
        if not data.get(field):
            raise ValueError(f"report payload is missing {field!r}")

    author = data["author"]
    if not isinstance(author, Mapping) or not author.get("type"):
        raise ValueError("report payload needs author.type")

    try:
        report_date = date.fromisoformat(str(data["report_date"]))
    except ValueError as exc:
        raise ValueError(f"report_date is not an ISO date: {data['report_date']!r}") from exc

    studies = data["studies"]
    if not isinstance(studies, list):
        raise ValueError("studies must be a list of study ids")

    derived = compute_report_id(
        task_id=str(data["task_id"]),
        report_date=report_date,
        author_type=str(author["type"]),
        studies=[str(study) for study in studies],
    )
    claimed = str(data.get("report_id") or derived)
    if claimed != derived:
        raise ValueError(
            "report_id does not match the report it claims to identify: "
            f"payload says {claimed}, content derives {derived}"
        )
    data["report_id"] = derived
    return FieldReport(**data)


def emit(payload: Mapping[str, Any], collection: Any) -> dict[str, Any]:
    """Upsert the report and prove the stored document can be read back."""
    report = build_report(payload)
    outcome = save_field_report(collection, report)

    stored = collection.find_one({"_id": report.report_id})
    if stored is None:
        raise RuntimeError(f"report {report.report_id} was not readable after the write")
    validate_document(stored)

    return {
        "report_id": report.report_id,
        "outcome": outcome,
        "report_date": report.report_date.isoformat(),
        "studies": list(report.studies),
        "observations": len(report.observations),
        "validated": True,
    }


def _collection_from_environment(collection_name: str, database: str) -> Any:
    uri = os.environ.get("LACLAUGPT_MONGODB_URI", "").strip()
    if not uri:
        raise RuntimeError(
            "LACLAUGPT_MONGODB_URI is not set; refusing to guess a database. "
            "Re-run with --dry-run to validate the report without writing."
        )

    from pymongo import MongoClient  # lazy: a dry run needs no driver installed

    client = MongoClient(uri, serverSelectionTimeoutMS=5000)
    return client[database][collection_name]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="laclaugpt-field-report",
        description="Validate a field_report_v1 JSON document and write it to MongoDB.",
    )
    parser.add_argument("--input", type=Path, required=True, help="report body as JSON")
    parser.add_argument(
        "--collection",
        default=DEFAULT_COLLECTION,
        help=f"Mongo collection (default {DEFAULT_COLLECTION})",
    )
    parser.add_argument(
        "--database",
        default=os.environ.get("LACLAUGPT_MONGODB_DATABASE", "laclaugpt"),
        help="Mongo database (default LACLAUGPT_MONGODB_DATABASE or 'laclaugpt')",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="validate and print identity + destination; write nothing",
    )
    args = parser.parse_args(argv)

    try:
        payload = json.loads(args.input.read_text(encoding="utf-8"))
    except OSError as exc:
        print(f"cannot read {args.input}: {exc}", file=sys.stderr)
        return 2
    except json.JSONDecodeError as exc:
        print(f"{args.input} is not valid JSON: {exc}", file=sys.stderr)
        return 2

    try:
        report = build_report(payload)
    except (ValueError, ValidationError) as exc:
        print(f"refusing an invalid field report: {exc}", file=sys.stderr)
        return 2

    if args.dry_run:
        print(
            json.dumps(
                {
                    "report_id": report.report_id,
                    "report_date": report.report_date.isoformat(),
                    "studies": list(report.studies),
                    "task_id": report.task_id,
                    "destination": f"{args.database}.{args.collection}",
                    "written": False,
                },
                indent=2,
            )
        )
        return 0

    try:
        collection = _collection_from_environment(args.collection, args.database)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    from pymongo.errors import PyMongoError  # lazy: only the write path needs the driver

    try:
        result = emit(payload, collection)
    except PyMongoError as exc:
        # A refused write (auth, network, timeout) is a configuration problem, not a
        # retryable success: say so and leave the report file where the caller put it.
        print(f"the database refused the write to {args.database}.{args.collection}: {exc}", file=sys.stderr)
        return 2
    except ValidationError as exc:  # stored document could not be re-validated
        print(f"stored document failed its read-back: {exc}", file=sys.stderr)
        return 3

    result["database"] = args.database
    result["collection"] = args.collection
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
