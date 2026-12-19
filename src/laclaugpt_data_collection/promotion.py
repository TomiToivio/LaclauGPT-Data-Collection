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
import io
import json
import os
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from typing import Any, Iterable, Protocol

from .url_registry import (
    FRESHNESS_WINDOW_HOURS,
    UrlRegistry,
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
    "archive_at",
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
    def put_if_absent(self, key: str, event: dict[str, Any]) -> dict[str, Any]: ...

    def get(self, key: str) -> dict[str, Any] | None: ...


class Destination(Protocol):
    def put_if_absent(self, key: str, record: dict[str, Any]) -> bool: ...

    def get(self, key: str) -> dict[str, Any] | None: ...


class ArchiveWriter(Protocol):
    def write(self, event: dict[str, Any], *, now: datetime) -> ArchiveManifest: ...


class MemoryOutbox:
    def __init__(self) -> None:
        self.events: dict[str, dict[str, Any]] = {}

    def put_if_absent(self, key: str, event: dict[str, Any]) -> dict[str, Any]:
        return self.events.setdefault(key, event)

    def get(self, key: str) -> dict[str, Any] | None:
        return self.events.get(key)


class MemoryDestination:
    def __init__(self) -> None:
        self.records: dict[str, dict[str, Any]] = {}

    def put_if_absent(self, key: str, record: dict[str, Any]) -> bool:
        inserted = dict(record)
        return self.records.setdefault(key, inserted) is inserted

    def get(self, key: str) -> dict[str, Any] | None:
        return self.records.get(key)


def csv_safe(value: Any) -> str:
    """Serialise a cell so a spreadsheet cannot execute it as a formula."""
    text = "" if value is None else str(value)
    return (
        "'" + text
        if text.startswith(_FORMULA_PREFIXES) or text.lstrip().startswith(_FORMULA_PREFIXES)
        else text
    )


def _durable_write(target: Path, payload: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor, temporary = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(temporary, target)
        except FileExistsError:
            if target.read_bytes() != payload:
                raise OSError("archive path already exists with different bytes") from None
        directory = os.open(target.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        os.unlink(temporary)


def _write_snapshot(
    rows: list[dict[str, Any]],
    root: Path,
    *,
    now: datetime,
    tag: str,
    schema_version: str = SCHEMA_VERSION,
) -> ArchiveManifest:
    if not tag or not all(c.isascii() and (c.isalnum() or c in "_-") for c in tag):
        raise ValueError("archive tag must be an ASCII name")
    day = now.astimezone(timezone.utc).strftime("%Y-%m-%d")
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=list(COLUMNS))
    writer.writeheader()
    for row in rows:
        writer.writerow({column: csv_safe(row.get(column, "")) for column in COLUMNS})
    payload = buffer.getvalue().encode("utf-8")
    digest = hashlib.sha256(payload).hexdigest()
    target = root / f"day={day}" / digest / f"{tag}.csv"
    receipt = ArchiveManifest(str(target), len(rows), digest, schema_version, day)
    manifest = target.with_suffix(".manifest.json")
    metadata = json.dumps(receipt.__dict__, sort_keys=True).encode("utf-8")
    _durable_write(target, payload)
    _durable_write(manifest, metadata)
    checked = target.read_bytes()
    if (
        hashlib.sha256(checked).hexdigest() != digest
        or sum(1 for _ in csv.DictReader(io.StringIO(checked.decode("utf-8")))) != len(rows)
        or manifest.read_bytes() != metadata
    ):
        raise OSError("archive read-back failed")
    return receipt


class CsvArchive:
    """Immutable UTC-partitioned CSV snapshots with read-back verified manifests."""

    def __init__(self, root: Path, *, schema_version: str = SCHEMA_VERSION) -> None:
        self.root = Path(root)
        self.schema_version = schema_version

    def write(self, event: dict[str, Any], *, now: datetime) -> ArchiveManifest:
        tag = "expired" if event.get("expired_at") else "promoted"
        return _write_snapshot(
            [event], self.root, now=now, tag=tag, schema_version=self.schema_version
        )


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

    def identity(self, url: str) -> str:
        # Project IDs are not necessarily safe delimiters. Encode the tuple unambiguously.
        return json.dumps((self.registry.project_id, url_key(url)), separators=(",", ":"))

    def promote(
        self, url: str, *, now: datetime, window_hours: int = FRESHNESS_WINDOW_HOURS
    ) -> PromotionOutcome:
        key = url_key(url)
        identity = self.identity(url)
        allowed, reason = self.registry.may_process(url, now=now, window_hours=window_hours)
        if not allowed:
            kind = (
                PromotionKind.SKIPPED_NOT_FRESH
                if reason.startswith("not_fresh:")
                else PromotionKind.SKIPPED_NOT_APPROVED
            )
            return PromotionOutcome(kind, key, reason)
        if self.destination.get(identity) is not None:
            return PromotionOutcome(PromotionKind.SKIPPED_ALREADY_PROMOTED, key, "already_promoted")

        event = self.outbox.get(identity)
        manifest: ArchiveManifest | None = None
        if event is None:
            entry = self.registry.entry(url)
            if entry is None:
                return PromotionOutcome(PromotionKind.SKIPPED_NOT_APPROVED, key, "unknown_url")
            event = {
                **entry,
                "promoted_at": now.isoformat(),
                "archive_at": now.isoformat(),
                "policy_version": self.policy_version,
            }
            if self.archive is not None:
                try:
                    manifest = self.archive.write(event, now=now)
                except OSError:
                    return PromotionOutcome(PromotionKind.FAILED_ARCHIVE, key, "archive_error")
            event = self.outbox.put_if_absent(identity, event)
        # A previous attempt can leave an outbox event without a destination. Resume it using
        # the frozen snapshot, not by fetching the URL again or marking it already promoted.
        if not self.destination.put_if_absent(identity, event):
            return PromotionOutcome(PromotionKind.SKIPPED_ALREADY_PROMOTED, key, "already_promoted")
        return PromotionOutcome(PromotionKind.PROMOTED, key, "ok", manifest)


def archive_queue(
    entries: Iterable[dict[str, Any]], root: Path, *, now: datetime, tag: str = "queue"
) -> ArchiveManifest:
    """Snapshot a cohort (promoted, held or expired), preserving earlier same-day batches."""
    return _write_snapshot(list(entries), Path(root), now=now, tag=tag)
