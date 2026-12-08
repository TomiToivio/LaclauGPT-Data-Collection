#!/usr/bin/env python3
"""Repair the bounded AI26 X details-payload backlog (#680), dry-run by default."""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

EXPECTED = 834
TOLERANCE = 10
VERSION = "issue680-v1"
START = "2026-12-06"
END = "2026-12-08"


def missing(value: Any) -> bool:
    return value is None or value == "" or value == 0


def repair_fields(row: dict[str, Any]) -> dict[str, Any]:
    source = row.get("source") or {}
    content = row.get("content") or {}
    metadata = source.get("raw_metadata") or {}
    collected = str(source.get("collected_at") or "")
    if (row.get("project_id") != "ai26" or source.get("platform") != "x"
            or not START <= collected < END or not missing(metadata.get("unix_timestamp"))):
        return {}
    raw = (row.get("raw_capture") or {}).get("payload") or {}
    details = raw.get("details") if isinstance(raw, dict) else None
    if not isinstance(details, dict):
        return {}
    ms = details.get("created_at_ms")
    if isinstance(ms, bool) or not isinstance(ms, (int, str)) or not str(ms).isdigit():
        return {}
    # The field is explicitly epoch milliseconds, not seconds.
    if not 10**12 <= int(ms) < 10**13:
        return {}
    timestamp = int(ms) // 1000
    dt = datetime.fromtimestamp(timestamp, timezone.utc)
    if dt.date() > datetime.fromisoformat(collected.replace("Z", "+00:00")).date():
        return {}
    fields: dict[str, Any] = {"source.raw_metadata.unix_timestamp": timestamp}
    if missing(source.get("created_at")):
        fields["source.created_at"] = dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    if missing(content.get("text")):
        text = details.get("full_text")
        if not isinstance(text, str) or not text.strip():
            return {}
        fields["content.text"] = text
    return fields


def plan(rows: list[dict[str, Any]]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    if not rows:
        return []
    if abs(len(rows) - EXPECTED) > TOLERANCE:
        raise ValueError(f"selection count {len(rows)} outside expected {EXPECTED} ± {TOLERANCE}")
    planned = [(row, repair_fields(row)) for row in rows]
    if any(not fields for _, fields in planned):
        raise ValueError("unrepairable or out-of-window records; no writes permitted")
    return planned


def backup(rows: list[dict[str, Any]], run_id: str) -> Path:
    from bson import json_util

    directory = Path("data/backups")
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{run_id}.json"
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(json_util.dumps(rows))
        handle.flush()
        os.fsync(handle.fileno())
    return path


def verify_fields(row: dict[str, Any], fields: dict[str, Any]) -> bool:
    for path, expected in fields.items():
        value: Any = row
        for key in path.split("."):
            value = value.get(key) if isinstance(value, dict) else None
        if value != expected:
            return False
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Apply after reviewing dry-run")
    args = parser.parse_args()
    from laclaugpt_data_collection.config import Settings
    from laclaugpt_data_collection.models import CollectionProvenance
    from laclaugpt_data_collection.storage.remote import MongoRecordStore

    settings = Settings()
    if settings.project_id != "ai26" or not settings.mongodb_uri or not settings.ai26_text_only:
        parser.error("configured AI26 text-only MongoDB profile required")
    namespace = settings.distributed_namespace.mongo_collection("records")
    if namespace != "ai26__records":
        parser.error("AI26 record namespace required")
    store = MongoRecordStore(settings.mongodb_uri, settings.mongodb_database, namespace,
                             "ai26", ensure_indexes=False)
    rows = store.ai26_x_backfill_candidates()
    print(json.dumps({"selected": len(rows), "expected": EXPECTED, "tolerance": TOLERANCE}))
    try:
        planned = plan(rows)
    except ValueError as exc:
        print(str(exc))
        return 2
    print(json.dumps({"repairable": len(planned), "text_repairs": sum(
        "content.text" in fields for _, fields in planned
    ), "date_repairs": sum("source.created_at" in fields for _, fields in planned)}))
    if not args.apply or not planned:
        return 0
    run_id = f"{VERSION}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}"
    backup(rows, run_id)
    provenance = CollectionProvenance(
        module="ai26-x-details-backfill", module_version=VERSION, run_id=run_id,
        method="repair_from_retained_raw_payload", metadata={"issue": 680},
    ).model_dump(mode="json")
    written = 0
    for row, fields in planned:
        if not store.apply_ai26_x_backfill(row, fields, provenance):
            print(json.dumps({"written": written, "conflict": True, "run_id": run_id}))
            return 1
        written += 1
    remaining = len(store.ai26_x_backfill_candidates())
    checked = 0
    # Compare persisted repair fields with values independently read from the retained payload.
    for row, fields in planned[:10]:
        saved = store.ai26_x_backfill_read(row["_id"])
        if (saved is None or not verify_fields(saved, fields)
                or saved.get("raw_capture") != row.get("raw_capture")):
            return 1
        checked += 1
    print(json.dumps({"written": written, "remaining": remaining, "spot_checked": checked,
                      "run_id": run_id}))
    return 0 if remaining == 0 and checked >= 10 else 1


if __name__ == "__main__":
    raise SystemExit(main())
