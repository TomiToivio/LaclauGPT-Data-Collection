"""Project-scoped URL registry: reserve before fetching, never collect the same URL twice (issue #273).

The registry is the durable answer to two questions the collectors kept answering in memory:

* **Has this URL been collected already?** Once a URL is collected it is never fetched again
  automatically; a researcher-authorised replay uses the stored data instead of re-fetching.
* **Is this URL fresh enough to process?** The live workflow only processes posts published within a
  hard seven-day window, evaluated at selection, at promotion and at worker start.

Identity comes from :func:`laclaugpt_data_collection.models.canonicalize_source_url` — the same
canonicaliser the canonical record uses, so a registry entry and a stored record cannot disagree
about what "the same URL" means.

Reservation is a *lease*: a collector that crashes mid-fetch leaves a lease that expires, so a failed
fetch is retried rather than being mistaken for a collected URL.
"""

from __future__ import annotations

import hashlib
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from typing import Any, Protocol
from uuid import uuid4

from .models import canonicalize_source_url

#: The live AI26 processing window, in hours, from issue #273.
FRESHNESS_WINDOW_HOURS = 168


class Status(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    NOT_APPROVED = "not_approved"
    EXPIRED = "expired"


class ReserveKind(StrEnum):
    RESERVED = "reserved"
    ALREADY_COLLECTED = "already_collected"
    ALREADY_PENDING = "already_pending"
    LEASE_BUSY = "lease_busy"


class Freshness(StrEnum):
    FRESH = "fresh"
    TOO_OLD = "too_old"
    UNKNOWN = "unknown"
    FUTURE = "future"


@dataclass(frozen=True)
class Reservation:
    kind: ReserveKind
    url_key: str
    entry: dict[str, Any] = field(default_factory=dict)

    @property
    def lease_token(self) -> str:
        return str(self.entry.get("lease_token", "")) if self.may_fetch else ""

    @property
    def may_fetch(self) -> bool:
        return self.kind is ReserveKind.RESERVED


def url_key(url: str) -> str:
    """Stable registry key: a hash of the canonical URL, prefixed so it is legible in logs."""
    canonical = canonicalize_source_url(url)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return f"url:{digest[:32]}"


def publication_freshness(
    published_at: datetime | str | None,
    now: datetime,
    *,
    window_hours: int = FRESHNESS_WINDOW_HOURS,
) -> Freshness:
    """Classify a publication timestamp against the live window.

    A record exactly on the boundary is eligible. A missing, unparseable or implausibly future
    timestamp goes to metadata review — it is never silently treated as fresh, because "we could not
    date it" and "it is new" are different facts.
    """
    if published_at is None or published_at == "":
        return Freshness.UNKNOWN
    if isinstance(published_at, str):
        try:
            parsed = datetime.fromisoformat(published_at.replace("Z", "+00:00"))
        except ValueError:
            return Freshness.UNKNOWN
    elif isinstance(published_at, datetime):
        parsed = published_at
    else:
        return Freshness.UNKNOWN
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    now = now if now.tzinfo else now.replace(tzinfo=timezone.utc)

    if parsed > now:
        return Freshness.FUTURE
    if parsed < now - timedelta(hours=window_hours):
        return Freshness.TOO_OLD
    return Freshness.FRESH


class Store(Protocol):
    """The two atomic operations a registry needs; everything else is policy on top of them."""

    def insert_or_reserve(
        self, key: str, document: dict[str, Any], now: datetime
    ) -> Reservation: ...

    def update(
        self,
        project_id: str,
        key: str,
        patch: dict[str, Any],
        *,
        lease_token: str | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any] | None: ...

    def get(self, project_id: str, key: str) -> dict[str, Any] | None: ...


class MemoryStore:
    """In-process store for tests and for a collector that runs without MongoDB."""

    def __init__(self) -> None:
        self._documents: dict[tuple[str, str], dict[str, Any]] = {}
        self._lock = threading.Lock()

    def insert_or_reserve(self, key: str, document: dict[str, Any], now: datetime) -> Reservation:
        identity = (document["project_id"], key)
        with self._lock:
            existing = self._documents.get(identity)
            if existing is None:
                self._documents[identity] = dict(document)
                return Reservation(ReserveKind.RESERVED, key, dict(document))
            lease = existing.get("lease_until")
            collected = existing.get("collected_at")
            if collected:
                return Reservation(ReserveKind.ALREADY_COLLECTED, key, _public_entry(existing))
            if lease and lease > now:
                return Reservation(ReserveKind.LEASE_BUSY, key, _public_entry(existing))
            updated = {**existing, **_renewal(document), "attempts": existing["attempts"] + 1}
            self._documents[identity] = updated
            return Reservation(ReserveKind.RESERVED, key, dict(updated))

    def update(
        self,
        project_id: str,
        key: str,
        patch: dict[str, Any],
        *,
        lease_token: str | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any] | None:
        with self._lock:
            existing = self._documents.get((project_id, key))
            if existing is None:
                return None
            if lease_token is not None and (
                not lease_token
                or now is None
                or existing.get("lease_token") != lease_token
                or existing.get("lease_until") is None
                or existing["lease_until"] <= now
                or existing.get("collected_at") is not None
            ):
                return None
            existing.update(patch)
            return dict(existing)

    def get(self, project_id: str, key: str) -> dict[str, Any] | None:
        with self._lock:
            existing = self._documents.get((project_id, key))
            return dict(existing) if existing else None

    def all_documents(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(document) for document in self._documents.values()]


def _public_entry(document: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in document.items() if key != "lease_token"}


def _renewal(document: dict[str, Any]) -> dict[str, Any]:
    return {name: document[name] for name in ("lease_token", "lease_until")}


class UrlRegistry:
    """Reserve, collect, approve and expire URLs within one project.

    Every method takes ``now`` explicitly: a registry whose clock is implicit cannot be tested at the
    seven-day boundary, and that boundary is the whole point of the freshness rule.
    """

    def __init__(
        self,
        store: Store,
        *,
        project_id: str,
        policy_version: str = "",
        lease_seconds: int = 900,
        retention_days: int = 0,
    ) -> None:
        if not project_id.strip() or lease_seconds <= 0:
            raise ValueError("project_id and a positive lease duration are required")
        self.store = store
        self.project_id = project_id
        self.policy_version = policy_version
        self.lease_seconds = lease_seconds
        self.retention_days = retention_days

    # -- reservation -------------------------------------------------------------------------
    def reserve(
        self,
        url: str,
        *,
        now: datetime,
        published_at: datetime | str | None = None,
        source: str = "",
    ) -> Reservation:
        """Reserve a URL for this collector, or report why it must not be fetched."""
        key = url_key(url)
        document: dict[str, Any] = {
            "url_key": key,
            "project_id": self.project_id,
            "canonical_url": canonicalize_source_url(url),
            "url": url,
            "status": Status.PENDING.value,
            "collected_at": None,
            "lease_until": now + timedelta(seconds=self.lease_seconds),
            "lease_token": uuid4().hex,
            "first_seen_at": now,
            "published_at": published_at,
            "source": source,
            "policy_version": self.policy_version,
            "attempts": 1,
            "reason": "",
        }
        return self.store.insert_or_reserve(key, document, now)

    def mark_collected(
        self,
        url: str,
        *,
        now: datetime,
        lease_token: str,
        published_at: datetime | str | None = None,
    ) -> dict[str, Any] | None:
        """Record a successful fetch. The entry stays forever; the lease is released."""
        patch: dict[str, Any] = {
            "collected_at": now,
            "lease_until": None,
            "lease_token": None,
            "last_error": "",
        }
        if published_at is not None:
            patch["published_at"] = published_at
        if not lease_token:
            return None
        return self.store.update(
            self.project_id, url_key(url), patch, lease_token=lease_token, now=now
        )

    def mark_failed(
        self, url: str, *, now: datetime, reason: str, lease_token: str
    ) -> dict[str, Any] | None:
        """Record a failed fetch and release the lease so it can be retried.

        A failure must never look like a collection: this is the difference between "we have it" and
        "we tried".
        """
        if not lease_token:
            return None
        return self.store.update(
            self.project_id,
            url_key(url),
            {
                "lease_until": None,
                "lease_token": None,
                "last_error": reason,
                "last_attempt_at": now,
            },
            lease_token=lease_token,
            now=now,
        )

    # -- human decisions ---------------------------------------------------------------------
    def set_approval(
        self, url: str, *, status: Status, now: datetime, reason: str = ""
    ) -> dict[str, Any] | None:
        """Record a human relevance decision. Expiry is a different status and never a rejection."""
        if status not in (Status.APPROVED, Status.NOT_APPROVED, Status.EXPIRED):
            raise ValueError("set_approval accepts approved, not_approved or expired")
        patch: dict[str, Any] = {
            "status": status.value,
            "decided_at": now,
            "decided_by": "human",
            "reason": reason,
        }
        if reason:
            patch["review_history"] = [
                {"at": now.isoformat(), "decision": status.value, "reason": reason}
            ]
        return self.store.update(self.project_id, url_key(url), patch)

    def expire(
        self, url: str, *, now: datetime, reason: str = "review_hold_ttl"
    ) -> dict[str, Any] | None:
        """Expire a held record: retained, marked, and never counted as a rejection."""
        entry = self.store.get(self.project_id, url_key(url))
        if entry is None:
            return None
        if entry.get("collected_at") and entry.get("status") == Status.APPROVED.value:
            raise ValueError("an approved, collected record is not expirable")
        return self.store.update(
            self.project_id,
            url_key(url),
            {"status": Status.EXPIRED.value, "expired_at": now, "reason": reason},
        )

    # -- queries ----------------------------------------------------------------------------
    def entry(self, url: str) -> dict[str, Any] | None:
        entry = self.store.get(self.project_id, url_key(url))
        return _public_entry(entry) if entry is not None else None

    def is_fresh(
        self, url: str, *, now: datetime, window_hours: int = FRESHNESS_WINDOW_HOURS
    ) -> Freshness:
        entry = self.store.get(self.project_id, url_key(url))
        if entry is None:
            return Freshness.UNKNOWN
        return publication_freshness(entry.get("published_at"), now, window_hours=window_hours)

    def may_process(
        self, url: str, *, now: datetime, window_hours: int = FRESHNESS_WINDOW_HOURS
    ) -> tuple[bool, str]:
        """The single gate a worker asks before spending money: approved, collected, and fresh."""
        entry = self.store.get(self.project_id, url_key(url))
        if entry is None:
            return False, "unknown_url"
        if entry.get("status") != Status.APPROVED.value:
            return False, f"not_approved:{entry.get('status')}"
        if entry.get("collected_at") is None:
            return False, "not_collected"
        freshness = publication_freshness(entry.get("published_at"), now, window_hours=window_hours)
        if freshness is not Freshness.FRESH:
            return False, f"not_fresh:{freshness.value}"
        return True, "ok"


def ensure_indexes(collection: Any) -> None:
    """Create the indexes the atomic reservation depends on. Idempotent."""
    collection.create_index([("project_id", 1), ("url_key", 1)], unique=True)
    collection.create_index([("project_id", 1), ("status", 1)])
    collection.create_index([("lease_until", 1)])


class MongoStore:
    """Durable store: compare-and-set renewal and unique insert fence competing reservations.

    ``pymongo`` is imported lazily — the registry is usable with :class:`MemoryStore` on a machine
    that has no MongoDB, and the import error names the extra to install.
    """

    def __init__(self, collection: Any) -> None:
        self.collection = collection
        ensure_indexes(collection)

    @classmethod
    def from_uri(
        cls, uri: str, *, database: str, collection: str = "collected_urls"
    ) -> "MongoStore":
        try:
            from pymongo import MongoClient  # noqa: PLC0415 - optional dependency
        except ImportError as exc:  # pragma: no cover - depends on install
            raise RuntimeError(
                "pymongo is required for MongoStore; install the 'distributed' extra"
            ) from exc
        client = MongoClient(uri, serverSelectionTimeoutMS=5000, tz_aware=True)
        return cls(client[database][collection])

    def insert_or_reserve(self, key: str, document: dict[str, Any], now: datetime) -> Reservation:
        from pymongo import ReturnDocument
        from pymongo.errors import DuplicateKeyError

        identity = {"project_id": document["project_id"], "url_key": key}
        available = {
            **identity,
            "collected_at": None,
            "$or": [{"lease_until": None}, {"lease_until": {"$lte": now}}],
        }
        while True:
            updated = self.collection.find_one_and_update(
                available,
                {"$set": _renewal(document), "$inc": {"attempts": 1}},
                return_document=ReturnDocument.AFTER,
            )
            if updated is not None:
                return Reservation(ReserveKind.RESERVED, key, dict(updated))
            existing = self.collection.find_one(identity)
            if existing is None:
                try:
                    self.collection.insert_one(dict(document))
                except DuplicateKeyError:
                    # Another collector won the unique index. Re-read its actual state.
                    continue
                return Reservation(ReserveKind.RESERVED, key, dict(document))
            if existing.get("collected_at") is not None:
                return Reservation(ReserveKind.ALREADY_COLLECTED, key, _public_entry(existing))
            lease = existing.get("lease_until")
            if lease is not None:
                if not isinstance(lease, datetime):
                    raise ValueError("stored lease_until must be a BSON datetime or null")
                lease = lease if lease.tzinfo else lease.replace(tzinfo=timezone.utc)
                clock = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
                if lease > clock:
                    return Reservation(ReserveKind.LEASE_BUSY, key, _public_entry(existing))
            # The prior owner released/finished between update and read. Try CAS again.

    def update(
        self,
        project_id: str,
        key: str,
        patch: dict[str, Any],
        *,
        lease_token: str | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any] | None:
        from pymongo import ReturnDocument

        query: dict[str, Any] = {"project_id": project_id, "url_key": key}
        if lease_token is not None:
            if not lease_token or now is None:
                return None
            query.update(lease_token=lease_token, lease_until={"$gt": now}, collected_at=None)
        result = self.collection.find_one_and_update(
            query, {"$set": patch}, return_document=ReturnDocument.AFTER
        )
        return dict(result) if result is not None else None

    def get(self, project_id: str, key: str) -> dict[str, Any] | None:
        result = self.collection.find_one({"project_id": project_id, "url_key": key})
        return dict(result) if result is not None else None
