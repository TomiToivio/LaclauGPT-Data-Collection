"""Durable distributed state for browser-captured media (#568).

The canonical record collection is the source of truth for research metadata.
This small side collection records what happened to a media URL *before* the
canonical row has necessarily been written: pending, uploading, verified or
failed.  It also makes the reverse ordering safe: a video response can arrive
before, between or after its TikTok API metadata response, and the link is
recovered by URL without relying on a local SQLite database surviving a host
restart.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any


class MongoMediaStateStore:
    """Project-scoped media status documents in the shared MongoDB."""

    def __init__(
        self,
        uri: str,
        database: str,
        collection: str,
        *,
        project_id: str,
        client: Any | None = None,
    ) -> None:
        if not uri and client is None:
            raise ValueError("media state requires a MongoDB URI")
        # pymongo is an optional extra, and an injected client makes it unnecessary: import it only
        # when this store has to open the connection itself, so a caller (and CI) can keep the
        # module importable without the distributed dependencies installed.
        if client is None:
            try:
                from pymongo import MongoClient
            except ImportError as exc:  # pragma: no cover - optional dependency
                raise RuntimeError(
                    "Install laclaugpt-data-collection[distributed] for MongoDB media state"
                ) from exc
            client = MongoClient(uri)
        self.project_id = project_id
        self._client = client
        self._collection = self._client[database][collection]
        self._collection.create_index(
            [("project_id", 1), ("collection_id", 1), ("url", 1)],
            unique=True,
            name="media_url_unique",
        )
        self._collection.create_index(
            [("project_id", 1), ("collection_id", 1), ("status", 1)],
            name="media_status",
        )

    @staticmethod
    def _now() -> str:
        return datetime.now(UTC).isoformat(timespec="seconds")

    def _query(self, collection_id: str, url: str) -> dict[str, str]:
        return {
            "project_id": self.project_id,
            "collection_id": collection_id,
            "url": url,
        }

    def ensure_pending(
        self,
        *,
        collection_id: str,
        platform: str,
        source_id: str,
        media_index: int,
        url: str,
        media_key: str = "",
    ) -> None:
        """Create a pending row without overwriting a verified capture.

        A canonical metadata response normally arrives before the video bytes.  The
        pending row is what makes a missing video visible in the distributed plane
        immediately, instead of only after a cron pass discovers the record.
        """
        if not url:
            return
        now = self._now()
        self._collection.update_one(
            self._query(collection_id, url),
            {
                "$setOnInsert": {
                    "project_id": self.project_id,
                    "collection_id": collection_id,
                    "platform": platform,
                    "source_id": source_id,
                    "media_index": int(media_index),
                    "media_key": media_key,
                    "url": url,
                    "object_ref": "",
                    "sha256": "",
                    "byte_size": 0,
                    "mime_type": "",
                    "status": "pending",
                    "attempts": 0,
                    "created_at": now,
                },
                "$set": {"updated_at": now},
            },
            upsert=True,
        )

    def find(self, collection_id: str, url: str) -> dict[str, Any] | None:
        document = self._collection.find_one(self._query(collection_id, url))
        if document:
            document.pop("_id", None)
        return document

    def record_verified(
        self,
        *,
        collection_id: str,
        platform: str,
        source_id: str,
        media_index: int,
        url: str,
        media_key: str,
        object_ref: str,
        sha256: str,
        byte_size: int,
        mime_type: str,
    ) -> None:
        now = self._now()
        self._collection.update_one(
            self._query(collection_id, url),
            {
                "$set": {
                    "project_id": self.project_id,
                    "collection_id": collection_id,
                    "platform": platform,
                    "source_id": source_id,
                    "media_index": int(media_index),
                    "media_key": media_key,
                    "url": url,
                    "object_ref": object_ref,
                    "sha256": sha256,
                    "byte_size": int(byte_size),
                    "mime_type": mime_type,
                    "status": "verified",
                    "updated_at": now,
                },
                "$setOnInsert": {"created_at": now, "attempts": 0},
            },
            upsert=True,
        )

    def record_failed(
        self,
        *,
        collection_id: str,
        url: str,
        reason: str,
        attempts: int = 1,
    ) -> None:
        """Record a bounded failure without persisting signed URLs or exception text."""
        if not url:
            return
        self._collection.update_one(
            self._query(collection_id, url),
            {
                "$set": {
                    "status": "failed",
                    "failure_reason": str(reason)[:200],
                    "updated_at": self._now(),
                },
                "$inc": {"attempts": int(attempts)},
            },
            upsert=True,
        )

    def status_counts(self, collection_id: str) -> dict[str, int]:
        rows = self._collection.aggregate(
            [
                {"$match": {"project_id": self.project_id, "collection_id": collection_id}},
                {"$group": {"_id": "$status", "count": {"$sum": 1}}},
            ]
        )
        return {str(row["_id"] or "unknown"): int(row["count"]) for row in rows}
