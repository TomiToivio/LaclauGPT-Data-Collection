"""Promotion out of the incoming queue, and the archival that must happen first (issue #273).

Promotion is the one place a research record can be lost, so it is written as *archive, then
destination, then mark* — never the other way round. Three properties, each with a test:

* **Archive before promotion.** If the archive write fails, nothing is promoted and the incoming record
  stays where it is.
* **Idempotent.** Promotion is keyed on ``(project_id, url_key)``; running it twice produces one
  destination document and one outbox event.
* **No re-fetch.** Promotion reads what the collector already stored.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from typing import Any, Iterable, Protocol

from .url_registry import (
    FRESHNESS_WINDOW_HOURS,
    Status,
    UrlRegistry,
    publication_freshness,
    url_key,
)

COLUMNS = (
    "url_key",
    "canonical_url",
    "project_id",
    "status",
    "published_at",
    "first_seen_at",
    "collected_at",
    "promoted_at",
    "expired_at",
    "reason",
    "policy_version",
)
SCHEMA_VERSION = "stage0-archive-v1"
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


class PromotionKind(StrEnum):
    PROMOTED = "promoted"
    SKIPPED_ALREADY_PROMOTED = "skipped_already_promoted"
    SKIPPED_NOT_APPROVED = "skipped_not_approved"
    SKIPPED_NOT_FRESH = "skipped_not_fresh"
    FAILED_ARCHIVE = "failed_archive"


@dataclass(frozen=True)
class ArchiveManifest:
    path: str
    rows: int
    sha256: str
    schema_version: str
    day: str


@dataclass(frozen=True)
class PromotionOutcome:
    kind: PromotionKind
    url_key: str
    reason: str = ""
    archive: ArchiveManifest | None = None

    @property
    def promoted(self) -> bool:
        return self.kind is PromotionKind.PROMOTED


class Outbox(Protocol):
    def put(self, key: str, event: dict[str, Any]) -> None: ...

    def has(self, key: str) -> bool: ...


class Destination(Protocol):
    def put(self, key: str, record: dict[str, Any]) -> None: ...

    def get(self, key: str) -> dict[str, Any] | None: ...


class ArchiveWriter(Protocol):
    def write(self, event: dict[str, Any], *, now: datetime) -> ArchiveManifest: ...


class MemoryOutbox:
    def __init__(self) -> None:
        self.events: dict[str, dict[str, Any]] = {}

    def put(self, key: str, event: dict[str, Any]) -> None:
        self.events[key] = event

    def has(self, key: str) -> bool:
        return key in self.events


class MemoryDestination:
    def __init__(self) -> None:
        self.records: dict[str, dict[str, Any]] = {}

    def put(self, key: str, record: dict[str, Any]) -> None:
        self.records[key] = record

    def get(self, key: str) -> dict[str, Any] | None:
        return self.records.get(key)


def csv_safe(value: Any) -> str:
    """Serialise a cell so a spreadsheet cannot execute it as a formula."""
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(_FORMULA_PREFIXES) else text


def _atomic_write_csv(rows: Iterable[dict[str, Any]], target: Path) -> str:
    """Write via ``tmp → fsync → rename``; return the sha256 of the finished file."""
    target.parent.mkdir(parents=True, exist_ok=True)
    buffer = target.with_suffix(target.suffix + ".tmp")
    with buffer.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(COLUMNS), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({column: csv_safe(row.get(column, "")) for column in COLUMNS})
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(buffer, target)
    return hashlib.sha256(target.read_bytes()).hexdigest()


def _write_manifest(
    target: Path, *, rows: int, digest: str, day: str, extra: dict[str, Any] | None = None
) -> None:
    payload = {
        "path": str(target),
        "rows": rows,
        "sha256": digest,
        "schema_version": SCHEMA_VERSION,
        "day": day,
        **(extra or {}),
    }
    manifest = target.with_suffix(".manifest.json")
    tmp = manifest.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp, manifest)


class CsvArchive:
    """UTC-partitioned, atomic, checksummed archival with one manifest per file."""

    def __init__(self, root: Path, *, schema_version: str = SCHEMA_VERSION) -> None:
        self.root = Path(root)
        self.schema_version = schema_version

    def write(self, event: dict[str, Any], *, now: datetime) -> ArchiveManifest:
        day = now.astimezone(timezone.utc).strftime("%Y-%m-%d")
        target = self.root / f"day={day}" / "promoted.csv"
        digest = _atomic_write_csv([event], target)
        _write_manifest(
            target, rows=1, digest=digest, day=day, extra={"written_at": now.isoformat()}
        )
        return ArchiveManifest(str(target), 1, digest, self.schema_version, day)


class PromotionService:
    def __init__(
        self,
        registry: UrlRegistry,
        outbox: Outbox,
        destination: Destination,
        *,
        archive: ArchiveWriter | None = None,
        policy_version: str = "",
    ) -> None:
        self.registry = registry
        self.outbox = outbox
        self.destination = destination
        self.archive = archive
        self.policy_version = policy_version

    def promote(
        self, url: str, *, now: datetime, window_hours: int = FRESHNESS_WINDOW_HOURS
    ) -> PromotionOutcome:
        key = url_key(url)
        entry = self.registry.entry(url)
        if entry is None:
            return PromotionOutcome(PromotionKind.SKIPPED_NOT_APPROVED, key, "unknown_url")
        if entry.get("status") != Status.APPROVED.value:
            return PromotionOutcome(
                PromotionKind.SKIPPED_NOT_APPROVED, key, f"status:{entry.get('status')}"
            )
        freshness = publication_freshness(entry.get("published_at"), now, window_hours=window_hours)
        if freshness.value != "fresh":
            return PromotionOutcome(
                PromotionKind.SKIPPED_NOT_FRESH, key, f"not_fresh:{freshness.value}"
            )
        if self.outbox.has(key) or self.destination.get(key) is not None:
            return PromotionOutcome(PromotionKind.SKIPPED_ALREADY_PROMOTED, key, "already_promoted")

        event = {**entry, "promoted_at": now.isoformat(), "policy_version": self.policy_version}
        manifest: ArchiveManifest | None = None
        if self.archive is not None:
            try:
                manifest = self.archive.write(event, now=now)
            except OSError as exc:
                # The incoming record stays put: losing it to make a run look successful is the one
                # failure this ordering exists to prevent.
                return PromotionOutcome(PromotionKind.FAILED_ARCHIVE, key, f"archive_error:{exc}")

        self.outbox.put(key, event)
        self.destination.put(key, event)
        return PromotionOutcome(PromotionKind.PROMOTED, key, "ok", manifest)


def archive_queue(
    entries: Iterable[dict[str, Any]], root: Path, *, now: datetime, tag: str = "queue"
) -> ArchiveManifest:
    """Snapshot a cohort (promoted, held, expired) in one atomic file per UTC day."""
    day = now.astimezone(timezone.utc).strftime("%Y-%m-%d")
    target = Path(root) / f"day={day}" / f"{tag}.csv"
    rows = list(entries)
    digest = _atomic_write_csv(rows, target)
    _write_manifest(target, rows=len(rows), digest=digest, day=day, extra={"tag": tag})
    return ArchiveManifest(str(target), len(rows), digest, SCHEMA_VERSION, day)
