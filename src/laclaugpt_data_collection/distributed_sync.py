"""Bounded bridge from Firefox local capture output to shared distributed backends.

This is deliberately boring: the browser keeps its localhost-only backend while a
small CLI/cron worker mirrors canonical JSONL records into MongoDB/S3/Redis. It is
a safe first distributed-test step and can later be replaced by direct event-driven
handoff without changing the storage contract.

Two properties this module has to keep, both learned on NooPunk (#614):

* **A run must make progress, not re-mirror its own head.** The worker used to read
  the first ``limit`` lines of the first file on every run and claim its dedup key
  with the run id, so it re-scanned the same 100 records every 15 minutes and
  everything captured after them never reached the shared store at all. A byte
  cursor per file, advanced only past records that were settled, makes each run
  continue where the last one stopped.
* **A study that refuses unattributed posts must refuse them here too.** Deleting a
  mis-attributed record from the shared store was undone by the next sync, because
  the copy in the local capture output still counted as eligible. A record the study
  refuses is counted and stepped over, never ingested.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .config import Settings
from .distributed_capture import DistributedCaptureSink, HollowRecordError
from .models import CanonicalRecord
from .study import load_config

CURSOR_FILE = "distributed_sync_cursor.json"


def _identity_token(collection_id: str, source_url: str) -> str:
    identity = f"{collection_id}\n{source_url}"
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


def _cursor_path(data_root: Path) -> Path:
    return data_root / "state" / CURSOR_FILE


def _load_cursor(path: Path) -> dict[str, int]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    files = raw.get("files") if isinstance(raw, dict) else None
    if not isinstance(files, dict):
        return {}
    cursor: dict[str, int] = {}
    for name, value in files.items():
        if isinstance(value, dict) and isinstance(value.get("offset"), int):
            cursor[str(name)] = int(value["offset"])
    return cursor


def _save_cursor(path: Path, offsets: dict[str, int], sizes: dict[str, int]) -> None:
    payload = {
        "files": {
            name: {"offset": offset, "size_at_last_run": sizes.get(name, 0)}
            for name, offset in sorted(offsets.items())
        }
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    except OSError:
        # A cursor that cannot be written costs a rescan; it loses no record.
        pass


def _study_refuses_unattributed(study_config: str | Path) -> bool:
    try:
        return bool(load_config(study_config).drop_unattributed_x)
    except Exception:  # noqa: BLE001 - an unreadable config must not change behaviour
        return False


def _is_refused(record: dict[str, Any]) -> bool:
    """The canonical marker the capture path writes and the handoff reads (#503, #614)."""
    metadata = ((record.get("source") or {}).get("raw_metadata") or {})
    return bool(metadata.get("unattributed"))


def sync_normalized_records(
    settings: Settings,
    *,
    study_config: str | Path,
    data_root: Path,
    limit: int = 25,
) -> dict[str, Any]:
    """Mirror at most ``limit`` not-yet-settled canonical JSONL records into distributed storage."""
    if limit < 1:
        raise ValueError("limit must be at least 1")
    normalized = data_root / "normalized"
    if not normalized.is_dir():
        raise ValueError(f"normalized capture directory does not exist: {normalized}")

    sink = DistributedCaptureSink(settings)
    sink.assert_private_config(study_config)
    refuses_unattributed = _study_refuses_unattributed(study_config)

    cursor_path = _cursor_path(data_root)
    offsets = _load_cursor(cursor_path)
    sizes: dict[str, int] = {}

    scanned = 0
    synced = 0
    skipped = 0
    refused = 0
    errors: list[str] = []
    for path in sorted(normalized.glob("*.jsonl")):
        if scanned >= limit:
            break
        try:
            size = path.stat().st_size
        except OSError:
            continue
        sizes[path.name] = size
        offset = offsets.get(path.name, 0)
        if offset > size:
            # Rotated or truncated: the old offset points into a different file.
            offset = 0
        with path.open("rb") as handle:
            handle.seek(offset)
            while scanned < limit:
                line = handle.readline()
                if not line:
                    break
                if not line.strip():
                    offset = handle.tell()
                    continue
                scanned += 1
                try:
                    record = json.loads(line)
                    source_url = str(record.get("source_url") or "")
                    if not source_url:
                        raise ValueError("record has no source_url")
                    if refuses_unattributed and _is_refused(record):
                        # #614: this study's frame is a declared roster. The record stays in
                        # the local capture output for audit; it never crosses into the store.
                        refused += 1
                        offset = handle.tell()
                        continue
                    collection_id = str(record.get("collection_id") or settings.project_id)
                    token = _identity_token(collection_id, source_url)
                    # Validate before claiming the dedup key; a failed sync must
                    # remain retryable after the capture has been repaired.
                    canonical = CanonicalRecord.model_validate({
                        k: v for k, v in record.items() if k in CanonicalRecord.model_fields
                    })
                    has_evidence = (
                        bool((canonical.content.text or "").strip())
                        or canonical.raw_capture.preserved
                        or bool(canonical.content.media_references)
                        or bool(canonical.content.file_references)
                    )
                    if not has_evidence:
                        # #322: same typed refusal as the sink, raised before the dedup
                        # claim so a repaired capture stays retryable, and carrying the
                        # source and URL into this function's per-line error list.
                        raise HollowRecordError(
                            source=str(record.get("source_name") or collection_id),
                            source_url=source_url,
                            collection_id=collection_id,
                        )
                    if sink.redis is not None and not sink.redis.acquire_once(
                        f"distributed-sync:{settings.run_id}:{token}",
                        ttl_seconds=7 * 24 * 3600,
                    ):
                        skipped += 1
                        offset = handle.tell()
                        continue
                    sink.ingest(record)
                    synced += 1
                    offset = handle.tell()
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"{path.name}:{scanned}: {str(exc)[:180]}")
                    # Leave the cursor on this line so the next run retries a capture that
                    # may be repaired, instead of stepping over it.
                    break
        offsets[path.name] = offset

    _save_cursor(cursor_path, offsets, sizes)

    return {
        "status": "ok" if not errors else "partial",
        "project_id": settings.project_id,
        "run_id": settings.run_id,
        "scanned": scanned,
        "synced": synced,
        "skipped": skipped,
        "refused": refused,
        "errors": errors,
    }
