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
from typing import Any, Protocol
from collections.abc import Iterable
from urllib.parse import parse_qsl, urlsplit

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


def verify_archive(target: Path) -> list[dict[str, str]]:
    """Read back the committed bytes and count before allowing any transition."""
    info = json.loads(target.with_suffix(".manifest.json").read_text(encoding="utf-8"))
    if hashlib.sha256(target.read_bytes()).hexdigest() != info["sha256"]:
        raise OSError("archive checksum mismatch")
    with target.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != list(COLUMNS) or info["schema_version"] != SCHEMA_VERSION:
            raise OSError("archive schema mismatch")
        rows = list(reader)
    if len(rows) != info["rows"]:
        raise OSError("archive count mismatch")
    return rows


class IncomingUrls:
    """Optional live adapter. The registry owns the durable queue and outbox state.

    All producers (including Firefox) supply a validated, durable source reference.
    Nothing here starts a collector. The destination accepts unique reference jobs.
    """

    def __init__(self, database, project_id: str, root: Path, *, allowed, window_hours=168):
        from .url_registry import MongoStore

        self.registry = UrlRegistry(MongoStore(database.collected_urls), project_id=project_id)
        if window_hours <= 0:
            raise ValueError("positive publication window required")
        self.rows = database.collected_urls
        from .url_registry import ensure_indexes
        ensure_indexes(self.rows)
        self.queue = database.incoming_urls
        self.allowed = allowed
        self.archive = CsvArchive(root)
        self.project = project_id
        self.window = window_hours

    def reserve(self, url, *, now, published_at=None, source=""):
        from .field_reports import public_url

        query = parse_qsl(urlsplit(url).query, keep_blank_values=True)
        if any(any(word in k.lower() for word in ("token", "password", "signature", "secret", "api_key", "session", "credential")) for k, _ in query):
            raise ValueError("private URL parameter")
        if not self.allowed(public_url(url)):
            raise ValueError("outside approved collection scope")
        return self.registry.reserve(url, now=now, published_at=published_at, source=source)

    def complete(self, lease, *, ref: str, now, published_at=None):
        """Fence stale workers by attempt number. Persist before materialising the queue."""
        if not ref or not lease.may_fetch or lease.entry["project_id"] != self.project:
            raise ValueError("invalid collection receipt")
        query = {"project_id": self.project, "url_key": lease.url_key,
                 "lease_token": lease.lease_token, "collected_at": None,
                 "lease_until": {"$gt": now}}
        patch = {"collected_at": now, "hold_since": now, "lease_token": None, "lease_until": None, "source_ref": ref,
                 "queued": False, "published_at": published_at or lease.entry.get("published_at")}
        if self.rows.update_one(query, {"$set": patch}).modified_count != 1:
            return False
        self.reconcile()
        return True

    def reconcile(self):
        for row in self.rows.find({"project_id": self.project, "queued": False}):
            self.queue.update_one({"_id": row["_id"]}, {"$setOnInsert": {
                "project_id": self.project, "url_key": row["url_key"],
                "source_ref": row["source_ref"]}}, upsert=True)
            self.rows.update_one({"_id": row["_id"]}, {"$set": {"queued": True}})

    def ready(self, now):
        from .queue_expiry import _as_utc
        from .url_registry import publication_freshness

        self.reconcile()
        rows = self.rows.find({"project_id": self.project, "queued": True,
                               "status": "approved", "delivered": {"$ne": True}})
        eligible = [r for r in rows if self.allowed(r["canonical_url"])
                    and publication_freshness(r["published_at"], now,
                    window_hours=self.window).value == "fresh"]
        return sorted(eligible, key=lambda r: (-_as_utc(r["published_at"]).timestamp(), r["url_key"]))

    def dispatch(self, destination, *, now):
        """Crash-safe replay uses the same destination identity after any interrupted write."""
        delivered = 0
        for row in self.ready(now):
            identity = {"_id": row["_id"], "project_id": self.project,
                        "status": "approved", "delivered": {"$ne": True},
                        "published_at": row["published_at"]}
            if "outbox" not in row:
                manifest = self.archive.write({**row, "promoted_at": now.isoformat()}, now=now)
                event = {"project_id": self.project, "source_ref": row["source_ref"],
                         "url_key": row["url_key"], "archive_sha256": manifest.sha256,
                         "archive_path": manifest.path}
                self.rows.update_one({**identity, "outbox": {"$exists": False}},
                                     {"$set": {"outbox": event}})
            current = self.rows.find_one(identity)
            if not current:
                continue
            event = current["outbox"]
            path = Path(event["archive_path"])
            verify_archive(path)
            if hashlib.sha256(path.read_bytes()).hexdigest() != event["archive_sha256"]:
                raise OSError("outbox archive changed")
            job = {k: event[k] for k in ("project_id", "source_ref", "url_key")}
            result = destination.update_one({"_id": row["_id"]}, {"$setOnInsert": job}, upsert=True)
            if destination.find_one({"_id": row["_id"], **job}) is None:
                raise RuntimeError("destination identity conflict")
            delivered += int(result.upserted_id is not None)
            self.rows.update_one(identity, {"$set": {"delivered": True}})
        return delivered

    def snapshot(self, *, now):
        """Archive pending and rejected rows even when expiry is disabled. Never purge."""
        return archive_queue(self.rows.find({"project_id": self.project,
                             "status": {"$in": ["pending", "not_approved", "expired"]}}),
                             self.archive.root, now=now, tag="unapproved")

    def collect(self, url, *, clock, fetch, source=""):
        """Shared pull hook. fetch returns a durable reference and post timestamp."""
        lease = self.reserve(url, now=clock(), source=source)
        if not lease.may_fetch:
            return False
        try:
            ref, date = fetch(url)
        except Exception:
            self.rows.update_one({"project_id": self.project, "url_key": lease.url_key,
                                  "lease_token": lease.lease_token, "collected_at": None},
                                 {"$set": {"lease_until": None, "lease_token": None, "last_error": "fetch_failed"}})
            raise
        return self.complete(lease, ref=ref, now=clock(), published_at=date)

    def expire_held(self, *, now, ttl_days=0):
        from .queue_expiry import plan_expiry

        plan = plan_expiry(self.rows.find({"project_id": self.project}), now=now, ttl_days=ttl_days)
        count = 0
        for row in plan.candidates:
            manifest = self.archive.write({**row, "status": "expired", "expired_at": now.isoformat()}, now=now)
            count += self.rows.update_one(
                {"_id": row["_id"], "project_id": self.project, "status": row["status"],
                 "lease_until": row.get("lease_until"), "attempts": row["attempts"]},
                {"$set": {"status": "expired", "expired_at": now,
                          "expiry_archive": manifest.path}}).modified_count
        return count

    def handoff(self, record, *, now):
        """Recheck the current decision before a live worker accepts a reference."""
        from .handoff import build_handoff

        url = record["source_url"]
        row = self.registry.entry(url)
        if not row or not row.get("delivered") or not self.allowed(url):
            raise ValueError("no delivered reference in scope")
        ok, reason = self.registry.may_process(url, now=now, window_hours=self.window)
        if not ok:
            raise ValueError(reason)
        return build_handoff(record, project_id=self.project)
