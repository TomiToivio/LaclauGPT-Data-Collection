"""Optional distributed backends for canonical Collection records."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from ..distributed import ProjectNamespace
from ..handoff import build_handoff
from ..models import CanonicalRecord, canonicalize_source_url


def _routing_metadata(record: CanonicalRecord, project_id: str) -> tuple[str, str]:
    """Read collection/arena routing metadata without making it analysis truth."""
    collection_id = ""
    arena = ""
    if record.provenance:
        metadata = record.provenance[-1].metadata
        collection_id = str(metadata.get("collection_id") or "")
        arena = str(metadata.get("arena") or "")
    collection_id = collection_id or str(record.source.raw_metadata.get("collection_id") or "")
    arena = arena or str(record.source.raw_metadata.get("arena") or "")
    return collection_id or project_id, arena


def _run_id(record: CanonicalRecord) -> str:
    if record.provenance:
        return str(record.provenance[-1].run_id or "")
    return ""


def _carry_forward_media_state(
    incoming: dict[str, Any], existing: Mapping[str, Any]
) -> None:
    """Copy resolved media back-references from a stored document into new payload.

    Issue #210: ``replace_one`` is a full-document replace, so a re-ingest that
    carries an empty ``object_ref`` would discard a pointer the media worker had
    already resolved. The object is still in the durable media index, but the
    downloader treats the terminal ``completed`` status as "nothing to do", so
    nothing would ever restore the pointer. Carrying it forward on every write
    stops the loss recurring; ``repair_media_references`` fixes refs already lost.

    Matching is on ``(media_index, url)`` so a shifted position cannot attach the
    wrong object. A ref the incoming record has genuinely dropped stays dropped.
    """
    def _refs(container: Any) -> list[dict[str, Any]]:
        if not isinstance(container, dict):
            return []
        refs = container.get("media_references")
        return [r for r in refs if isinstance(r, dict)] if isinstance(refs, list) else []

    incoming_refs = _refs(incoming.get("content"))
    if not incoming_refs:
        return
    stored_by_key: dict[tuple[int, str], dict[str, Any]] = {}
    for ref in _refs((existing or {}).get("content")):
        key = (int(ref.get("media_index", -1)), str(ref.get("url") or ""))
        if str(ref.get("object_ref") or ""):
            stored_by_key[key] = ref
    for position, ref in enumerate(incoming_refs):
        if str(ref.get("object_ref") or ""):
            continue
        prior = stored_by_key.get((int(ref.get("media_index", position)), str(ref.get("url") or "")))
        if prior is None:
            continue
        ref["object_ref"] = str(prior.get("object_ref") or "")
        if prior.get("checksum"):
            ref["checksum"] = str(prior["checksum"])
        prior_meta = prior.get("metadata")
        if isinstance(prior_meta, dict):
            metadata = ref.setdefault("metadata", {})
            for field in ("byte_size", "mime_type", "download_status"):
                if field in prior_meta and field not in metadata:
                    metadata[field] = prior_meta[field]
            metadata["carried_forward_from_prior_ingest"] = True


def _has_content(section: Mapping[str, Any]) -> bool:
    """True when a section carries a value a reader could use, not just schema defaults.

    ``human_readable`` is initialised by the model with ``generator``/``sections``/``generated_at``
    even when nothing was written, so a plain truthiness test treats it as content.
    """
    for key, value in section.items():
        if key in {"generator", "generated_at"}:
            continue
        if value not in (None, "", [], {}):
            return True
    return False


def _preserve_downstream_sections(incoming: dict[str, Any], existing: Mapping[str, Any]) -> None:
    """Keep downstream work and first-insertion state through a re-collect (issue #607).

    ``replace_one`` replaces the whole document. The collector's own record carries
    empty ``analysis``/``review``/``human_readable`` sections (it does not compute
    them), so a recapture would otherwise:
      * erase the ``analysis`` a downstream stage wrote,
      * erase the researcher's ``review`` (status and notes),
      * reset ``source.collected_at`` to the latest capture, losing the first one.

    The rule is section-by-section: an incoming section that is empty is replaced by
    the existing one; a non-empty incoming section wins (a genuine downstream write
    through this path is still possible). ``first_collected_at`` records the original
    collection time durably, so a later reader can distinguish first sighting from
    last capture even after many recaptures.
    """
    for section in ("analysis", "review", "human_readable"):
        incoming_section = incoming.get(section)
        existing_section = existing.get(section)
        if not isinstance(existing_section, Mapping) or not existing_section:
            continue
        if not isinstance(incoming_section, Mapping) or not _has_content(incoming_section):
            incoming[section] = dict(existing_section)

    # A merged record (study consolidation) keeps its origin through a re-collect:
    # the collector rebuilds the document from the feed row and knows nothing about
    # the merge, so without this a routine upsert would erase where the record came
    # from (observed 2026-12-08: 22 merged FI27 records lost their merge block when
    # AI26 re-collected the same articles).
    incoming_merge = incoming.get("merge")
    existing_merge = existing.get("merge")
    if (not isinstance(incoming_merge, Mapping) or not incoming_merge) and isinstance(
        existing_merge, Mapping
    ) and existing_merge:
        incoming["merge"] = dict(existing_merge)

    incoming_source = incoming.setdefault("source", {})
    existing_source = existing.get("source") or {}
    if not isinstance(existing_source, Mapping):
        return
    existing_metadata = existing_source.get("raw_metadata")
    if isinstance(existing_metadata, Mapping) and existing_metadata:
        incoming_metadata = incoming_source.setdefault("raw_metadata", {})
        if not isinstance(incoming_metadata, Mapping):
            incoming_metadata = {}
            incoming_source["raw_metadata"] = incoming_metadata
        for key in ("legacy_project_id", "legacy_collection_id"):
            if existing_metadata.get(key) and not incoming_metadata.get(key):
                incoming_metadata[key] = existing_metadata[key]
    incoming_provenance = incoming.get("provenance")
    if isinstance(incoming_provenance, list):
        for event in existing.get("provenance") or []:
            if isinstance(event, Mapping) and event.get("stage") == "merge":
                if event not in incoming_provenance:
                    incoming_provenance.insert(0, dict(event))
    existing_collected = existing_source.get("collected_at")
    if existing_collected:
        # First insertion is an immutable fact; recapture time is not "when we first saw it".
        incoming_source.setdefault("first_collected_at", existing_collected)
        incoming_source["collected_at"] = existing_collected


def _preserve_ai26_raw_history(incoming: dict[str, Any], existing: Mapping[str, Any]) -> None:
    """Keep historical pending events and object references without mislabelling new raw JSON."""
    previous_metadata = (existing.get("source") or {}).get("raw_metadata") or {}
    incoming_metadata = incoming.setdefault("source", {}).setdefault("raw_metadata", {})
    # Archive-only annotations are operational metadata, never analysis inputs.
    for key in ("ai26_attachment_archive", "ai26_archive_checked_at"):
        if key in previous_metadata:
            incoming_metadata[key] = previous_metadata[key]
    old = existing.get("raw_capture") or {}
    new = incoming.get("raw_capture") or {}
    provenance = incoming.setdefault("provenance", [])
    for event in existing.get("provenance") or []:
        if (event.get("metadata") or {}).get("raw_capture_pending") and event not in provenance:
            provenance.insert(0, event)
    if old.get("ref") and old.get("ref") != new.get("ref"):
        if not new.get("ref") and old.get("checksum") and old.get("checksum") == new.get("checksum"):
            new["ref"] = old["ref"]
        elif provenance:
            # Old reference identifies an earlier capture, not the current payload.
            metadata = provenance[-1].setdefault("metadata", {})
            history = metadata.setdefault("historical_raw_objects", [])
            previous = {"ref": old["ref"], "checksum": old.get("checksum", "")}
            if previous not in history:
                history.append(previous)
    for event in existing.get("provenance") or []:
        if (event.get("metadata") or {}).get("historical_raw_objects") and event not in provenance:
            provenance.insert(0, event)


class MongoRecordStore:
    def __init__(
        self,
        uri: str,
        database: str,
        collection: str,
        project_id: str,
        *,
        ensure_indexes: bool = True,
    ) -> None:
        try:
            from pymongo import MongoClient
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise RuntimeError("Install laclaugpt-data-collection[distributed] for MongoDB") from exc
        self.project_id = project_id
        self._client = MongoClient(uri)
        self._collection = self._client[database][collection]
        if not ensure_indexes:
            return
        # Old pilot builds used source_url alone as a unique key. That prevents a
        # shared runtime from preserving the same public source in two studies.
        try:
            if "source_url_unique" in self._collection.index_information():
                self._collection.drop_index("source_url_unique")
        except (AttributeError, TypeError):  # pragma: no cover - simple fakes/mocks
            pass
        self._collection.create_index(
            [("project_id", 1), ("collection_id", 1), ("source_url", 1)],
            unique=True,
            name="routing_source_unique",
        )
        self._collection.create_index([("project_id", 1)], name="project_id")
        self._collection.create_index([("collection_id", 1)], name="collection_id")
        self._collection.create_index([("arena", 1)], name="arena")
        self._collection.create_index(
            [
                ("handoff.status", 1),
                ("handoff.source_priority", 1),
                ("handoff.published_at", -1),
                ("source_url", 1),
            ],
            name="analysis_ready_order",
        )
        self._collection.create_index(
            [("handoff.handoff_key", 1)],
            name="handoff_key",
        )
        # #901: timestamp-sorted reads on ai26__records (e.g. the product
        # freshness/latest-row queries in this module and the monitoring probe)
        # sort on the nested source timestamp. A full scan of the collection cost
        # ~11.5 s under shared-host load; this non-unique index makes those reads
        # index-backed. `_id`-desc remains the fallback for inserted-order reads.
        self._collection.create_index(
            [("source.created_at", 1)],
            name="source_created_at",
        )

    @property
    def database(self) -> str:
        return str(self._collection.database.name)

    @property
    def collection(self) -> str:
        return str(self._collection.name)

    def ping(self) -> bool:
        """Check the configured central record store."""
        self._client.admin.command("ping")
        return True

    def _payload(self, record: CanonicalRecord) -> dict[str, Any]:
        payload = record.model_dump(mode="json")
        collection_id, arena = _routing_metadata(record, self.project_id)
        payload["project_id"] = self.project_id
        payload["collection_id"] = collection_id
        payload["arena"] = arena
        payload["handoff"] = build_handoff(
            payload,
            project_id=self.project_id,
            run_id=_run_id(record),
        )
        return payload

    def _query(self, record: CanonicalRecord) -> dict[str, str]:
        collection_id, _ = _routing_metadata(record, self.project_id)
        return {
            "source_url": record.source_url,
            "project_id": self.project_id,
            "collection_id": collection_id,
        }

    def upsert(self, record: CanonicalRecord) -> bool:
        """Persist one record; return True when it was newly created (issue #222).

        ``replace_one(..., upsert=True)`` collapses a re-sync onto the existing
        document, so the write is idempotent but the caller cannot tell a new
        document from a re-write. The collection cycle needs exactly that
        distinction to report corpus growth rather than sync operations.

        It also replaces the whole document, which is how issue #210 lost media
        back-references: a re-ingest of a record whose object was already
        downloaded came back with ``object_ref == ""`` and the durable media
        index then skipped the repair as "already complete". So the payload
        carries forward any ``object_ref``/``checksum`` the stored document had
        for the same media ref, before writing.

        Resolution: read the existing document once, merge media state into the
        payload, write, and report whether the document was newly created. The
        ``source_url``/``project_id``/``collection_id`` triple is unique by index,
        and this is a single-machine collector, so the read-then-write is not a
        correctness race (a concurrent duplicate would still land one document;
        the return value is a metric, not a concurrency guarantee).
        """
        existing = self._collection.find_one(self._query(record))
        payload = self._payload(record)
        if existing:
            _carry_forward_media_state(payload, existing)
            # Issue #607: a re-collect must not destroy downstream work. The collector's
            # record carries an empty analysis/review/human_readable section, and
            # replace_one replaces the whole document, so a recapture would wipe the
            # analysis a downstream stage had written, the researcher's review notes and
            # the collected_at of the *first* insertion. Preserve those sections when the
            # incoming record has nothing to say about them; a genuine downstream write
            # (non-empty incoming) still wins.
            _preserve_downstream_sections(payload, existing)
            if record.source.source_type == "parliamentary_speech":
                previous = (existing.get("source") or {}).get("raw_metadata") or {}
                current = record.source.raw_metadata
                prior_revision = previous.get("content_revision")
                history = list(previous.get("speech_revision_history") or [])
                if prior_revision and prior_revision != current.get("content_revision"):
                    history.append({
                        "revision": prior_revision,
                        "collected_at": (existing.get("source") or {}).get("collected_at"),
                        "text": (existing.get("content") or {}).get("text"),
                    })
                payload["source"]["raw_metadata"]["speech_revision_history"] = history[-10:]

            if self.project_id == "ai26":
                _preserve_ai26_raw_history(payload, existing)
            # Recompute AFTER restoring durable references (#287).
            payload["handoff"] = build_handoff(
                payload, project_id=self.project_id, run_id=_run_id(record)
            )
        # Exact replays from another collector must not replace completed analysis.
        # Keep the existing handoff (including any downstream state) and add capture
        # provenance only, while a genuinely changed source revision can be re-analysed.
        if (
            existing
            and (existing.get("handoff") or {}).get("revision") == payload["handoff"]["revision"]
            and record.source.platform in {"x", "twitter"}
            and self.project_id == "ai26"
        ):
            self._collection.update_one(
                self._query(record),
                {"$addToSet": {"provenance": {"$each": payload["provenance"]}}},
            )
            return False
        result = self._collection.replace_one(
            self._query(record),
            payload,
            upsert=True,
        )
        return getattr(result, "upserted_id", None) is not None if result is not None else existing is None

    def ai26_x_backfill_candidates(self, *, limit: int = 1000) -> list[dict[str, Any]]:
        """Read only the affected AI26 X timestamp backlog; no new indexes."""
        if self.project_id != "ai26" or self.collection != "ai26__records":
            raise ValueError("AI26 record namespace required")
        return list(self._collection.find({
            "project_id": "ai26",
            "source.platform": "x",
            "source.collected_at": {"$gte": "2026-12-06"},
            "source.raw_metadata.unix_timestamp": {"$in": [0, None]},
        }).limit(limit))

    def apply_ai26_x_backfill(
        self, document: dict[str, Any], fields: dict[str, Any], provenance: dict[str, Any]
    ) -> bool:
        """Atomic guarded patch; preserve unrelated fields and concurrent writes."""
        if self.project_id != "ai26" or self.collection != "ai26__records":
            raise ValueError("AI26 record namespace required")
        if not fields or set(fields) - {
            "content.text", "source.created_at", "source.raw_metadata.unix_timestamp"
        }:
            raise ValueError("unexpected repair fields")
        import copy

        repaired = copy.deepcopy(document)
        for path, value in fields.items():
            parent = repaired
            parts = path.split(".")
            for part in parts[:-1]:
                parent = parent.setdefault(part, {})
            old = parent.get(parts[-1])
            if old not in (None, "", 0):
                raise ValueError("refusing to overwrite populated field")
            parent[parts[-1]] = value
        previous = document.get("handoff") or {}
        handoff = build_handoff(
            repaired, project_id="ai26", run_id=str(previous.get("run_id") or "")
        )
        # Guard the complete input sections used for derivation/handoff, not downstream analysis.
        query: dict[str, Any] = {
            "_id": document["_id"], "project_id": "ai26",
            "source.platform": "x", "source.collected_at": {"$gte": "2026-12-06", "$lt": "2026-12-08"},
        }
        for key in ("source", "content", "raw_capture", "handoff", "collection_id", "arena"):
            query[key] = {"$eq": document[key]} if key in document else {"$exists": False}
        result = self._collection.update_one(
            query, {"$set": {**fields, "handoff": handoff}, "$push": {"provenance": provenance}}
        )
        return bool(result.modified_count)

    def ai26_x_backfill_read(self, document_id: Any) -> dict[str, Any] | None:
        if self.project_id != "ai26" or self.collection != "ai26__records":
            raise ValueError("AI26 record namespace required")
        return self._collection.find_one({"_id": document_id, "project_id": "ai26", "source.platform": "x"})

    def ai26_handoff_published_candidates(self, *, limit: int = 2000) -> list[dict[str, Any]]:
        """X records whose source time was repaired but whose handoff was never rebuilt.

        The #680 backfill repaired ``source.created_at``/``source.raw_metadata.unix_timestamp``
        but the stored ``handoff.published_at`` stayed null for the same rows, so they are
        invisible to the time-ordered handoff index. These candidates are the rows where the
        source time now exists but the derived handoff field does not (#706).
        """
        if self.project_id != "ai26" or self.collection != "ai26__records":
            raise ValueError("AI26 record namespace required")
        return list(self._collection.find({
            "project_id": "ai26",
            "source.platform": {"$in": ["x", "twitter"]},
            "source.created_at": {"$nin": [None, ""]},
            "handoff.published_at": {"$in": [None, ""]},
        }).limit(limit))

    def apply_ai26_handoff_published_at(
        self,
        document: dict[str, Any],
        *,
        published_at: str,
        provenance: dict[str, Any],
    ) -> bool:
        """Guardedly re-derive ``handoff.published_at`` from the repaired source time.

        Only the stated field is written, and only when the stored value is still null:
        an existing published_at is never overwritten. The write goes through this store
        (the canonical adapter) and is scoped to the AI26 record namespace (#706).
        """
        if self.project_id != "ai26" or self.collection != "ai26__records":
            raise ValueError("AI26 record namespace required")
        if not published_at:
            raise ValueError("published_at must be a derived ISO timestamp")
        result = self._collection.update_one(
            {
                "_id": document["_id"],
                "project_id": "ai26",
                "source.platform": {"$in": ["x", "twitter"]},
                "handoff.published_at": {"$in": [None, ""]},
            },
            {
                "$set": {"handoff.published_at": published_at},
                "$push": {"provenance": provenance},
            },
        )
        return bool(result.modified_count)

    def link_media_reference(
        self,
        *,
        collection_id: str,
        source_id: str,
        media_index: int,
        url: str,
        object_ref: str,
        sha256: str,
        byte_size: int,
        mime_type: str,
    ) -> bool:
        """Attach a verified object to one canonical row, immediately.

        The browser can deliver a video after its API metadata row has already
        reached MongoDB.  Waiting for the next media cycle would leave the row
        ``waiting_media`` even though the bytes are already durable in Allas.
        This targeted update is idempotent and recomputes the handoff envelope so
        downstream analysis sees the new readiness without a rewrite race.
        """
        query = {
            "project_id": self.project_id,
            "collection_id": collection_id,
            "source_url": source_id,
        }
        document = self._collection.find_one(query)
        if document is None:
            return False
        content = document.get("content")
        if not isinstance(content, dict):
            return False
        refs = content.get("media_references")
        if not isinstance(refs, list):
            return False
        changed = False
        for position, ref in enumerate(refs):
            if not isinstance(ref, dict):
                continue
            if int(ref.get("media_index", position)) != media_index:
                continue
            if str(ref.get("url") or "") != url:
                continue
            ref["object_ref"] = object_ref
            ref["checksum"] = sha256
            metadata = ref.setdefault("metadata", {})
            metadata["byte_size"] = byte_size
            metadata["mime_type"] = mime_type
            metadata["download_status"] = "completed"
            changed = True
            break
        if not changed:
            return False
        document.pop("_id", None)
        document["handoff"] = build_handoff(
            document,
            project_id=self.project_id,
            run_id=str((document.get("handoff") or {}).get("run_id") or ""),
        )
        self._collection.replace_one(query, document)
        return True

    def upsert_many(self, records: Iterable[CanonicalRecord]) -> None:
        """Apply the same preservation rules to batch and single-record writes."""
        for record in records:
            self.upsert(record)

    def contains(self, source_url: str, *, collection_id: str | None = None) -> bool:
        identity = canonicalize_source_url(source_url)
        query: dict[str, Any] = {"source_url": identity, "project_id": self.project_id}
        if collection_id:
            query["collection_id"] = collection_id
        return self._collection.find_one(query, {"_id": 1}) is not None

    def document_id(self, source_url: str, *, collection_id: str | None = None) -> str | None:
        """Return the stored document id for a routed source, if present (issue #642).

        A submit call must be verifiable at the destination it reports. Returning
        the id lets the caller read the record back instead of trusting ``inserted``.
        """
        identity = canonicalize_source_url(source_url)
        query: dict[str, Any] = {"source_url": identity, "project_id": self.project_id}
        if collection_id:
            query["collection_id"] = collection_id
        document = self._collection.find_one(query, {"_id": 1})
        return str(document["_id"]) if document else None

    def news_already_collected(self, source_url: str, *, collection_id: str) -> bool:
        """Skip existing article identities except explicitly retryable translations."""
        query = {
            "source_url": canonicalize_source_url(source_url),
            "project_id": self.project_id,
            "collection_id": collection_id,
            "source.raw_metadata.translation_status": {"$ne": "retry"},
        }
        return self._collection.find_one(query, {"_id": 1}) is not None

    def pending_eduskunta_translations(self, *, collection_id: str, limit: int) -> list[CanonicalRecord]:
        query = {
            "project_id": self.project_id, "collection_id": collection_id,
            "source.source_type": "parliamentary_speech",
            "source.raw_metadata.translation_status": "pending",
        }
        rows = self._collection.find(query).sort("source.created_at", 1).limit(limit)
        return [CanonicalRecord.model_validate({
            key: value for key, value in row.items() if key in CanonicalRecord.model_fields
        }) for row in rows]

    def eduskunta_revision_collected(self, record: CanonicalRecord, *, collection_id: str) -> bool:
        query = {
            "source_url": record.source_url, "project_id": self.project_id,
            "collection_id": collection_id,
            "source.raw_metadata.content_revision": record.source.raw_metadata["content_revision"],
            "source.raw_metadata.translation_status": "complete",
        }
        return self._collection.find_one(query, {"_id": 1}) is not None

    def count_by_source_since(
        self,
        source_name: str,
        *,
        since_iso: str,
        collection_id: str | None = None,
    ) -> int:
        """Count records a source has contributed at or after `since_iso` (issue #215).

        Read-only and bounded: one indexed count, used to enforce the study's
        declared per-source daily cap. A missing index degrades to a scan, so the
        caller can pass a small window; the daily cap only needs today.
        """
        query: dict[str, Any] = {
            "project_id": self.project_id,
            "provenance.captured_at": {"$gte": since_iso},
            "$or": [
                {"source.raw_metadata.source_name": source_name},
                {"source.name": source_name},
                {"source.author": source_name},
            ],
        }
        if collection_id:
            query["collection_id"] = collection_id
        try:
            return int(self._collection.count_documents(query))
        except Exception:  # noqa: BLE001 - a cap must never fail collection
            return 0

    def pending_media_records(
        self,
        *,
        collection_id: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Return a bounded set of canonical records with unresolved media refs."""
        if limit < 1:
            raise ValueError("limit must be at least 1")
        query: dict[str, Any] = {
            "project_id": self.project_id,
            "content.media_references": {
                "$elemMatch": {
                    "url": {"$exists": True, "$ne": ""},
                    "$or": [
                        {"object_ref": {"$exists": False}},
                        {"object_ref": ""},
                    ],
                }
            },
        }
        if collection_id:
            query["collection_id"] = collection_id
        cursor = self._collection.find(query).limit(limit)
        return [
            {
                key: value
                for key, value in document.items()
                if key not in {"_id", "handoff"}
            }
            for document in cursor
        ]

    def reconcile_waiting_media(self, *, collection_id: str | None = None, limit: int = 100) -> int:
        """Repair stale waiting_media envelopes without re-downloading or re-ingesting.

        Two classes reach this method, and both are stale *envelopes*, not pending work:

        * the #287 case — media is resolved but the envelope still says waiting;
        * the #412 case — the record carries no media reference at all, so it can never produce a
          download job. 59 AI26 records sat in that state for three weeks: scanned every cycle,
          reported as ``skipped``, and never eligible for analysis. ``media_ready()`` answers
          ``no_media_required`` for a record with no references, so recomputing such an envelope
          promotes it to ready on its text alone.

        The method therefore recomputes **every** waiting_media envelope in the collection rather
        than filtering for the shapes it knows how to repair: a record that still needs media
        recomputes to waiting_media and is left untouched, so the filter was only ever an
        optimisation that also hid the second class.

        Only the handoff field is updated, preserving the canonical record and its resolved object
        references. A compare-and-set avoids overwriting a handoff that another worker has already
        changed.
        """
        if limit < 1:
            raise ValueError("limit must be at least 1")
        query: dict[str, Any] = {
            "project_id": self.project_id,
            "handoff.status": "waiting_media",
        }
        if collection_id:
            query["collection_id"] = collection_id
        repaired = 0
        for document in self._collection.find(query).limit(limit):
            previous = document.get("handoff") or {}
            handoff = build_handoff(
                document,
                project_id=self.project_id,
                run_id=str(previous.get("run_id") or ""),
            )
            if handoff["status"] != "ready":
                continue
            result = self._collection.update_one(
                {
                    "_id": document["_id"],
                    "project_id": self.project_id,
                    "handoff.status": "waiting_media",
                    "handoff.handoff_key": previous.get("handoff_key"),
                },
                {"$set": {"handoff": handoff}},
            )
            repaired += int(result.modified_count)
        return repaired

    @staticmethod
    def from_document(document: dict[str, Any]) -> CanonicalRecord:
        """Reconstruct canonical semantics without backend routing/handoff metadata."""
        return CanonicalRecord.model_validate(
            {
                key: value
                for key, value in document.items()
                if key not in {"_id", "project_id", "collection_id", "arena", "handoff"}
            }
        )


class ObjectStoreError(RuntimeError):
    """An object-store operation failed, in a form a cron operator can act on.

    Issue #233 criterion 5: a failure must "surface actionable diagnostics". The
    `reason` is a stable token, so a log reader or a test can branch on it without
    parsing a vendor message.
    """

    def __init__(self, message: str, *, reason: str = "unknown") -> None:
        super().__init__(message)
        self.reason = reason


def classify_object_store_failure(exc: BaseException) -> str:
    """Map a storage exception onto a stable, actionable reason token.

    The classes matter operationally because the remedy differs: an expired CSC
    Allas token must be renewed, a wrong bucket/prefix must be fixed in config, a
    transport failure just needs a retry, and a missing object means the upload did
    not land. Collapsing them into one "upload failed" is what makes unattended cron
    undiagnosable.
    """
    code = str(getattr(exc, "response", {}).get("Error", {}).get("Code", "") or "")
    status = getattr(exc, "response", {}).get("ResponseMetadata", {}).get("HTTPStatusCode")
    text = f"{code} {exc}".casefold()
    if code in {"ExpiredToken", "TokenRefreshRequired", "InvalidToken", "RequestExpired"}:
        return "credential_expired"
    if code in {"AccessDenied", "InvalidAccessKeyId", "SignatureDoesNotMatch", "403"}:
        return "credential_rejected"
    if code in {"NoSuchBucket", "404"} or "nosuchbucket" in text:
        return "bucket_or_prefix_wrong"
    if code in {"QuotaExceeded", "507"} or status == 507 or "quota" in text:
        # Issue #396: a full bucket is not an unknown failure. It is the one reason whose remedy
        # is "free space or raise the quota", and it is the one that must not drop a record.
        return "quota_exhausted"
    if code in {"NoSuchKey", "NotFound"} or "not found" in text:
        return "object_missing"
    if code in {"SlowDown", "RequestTimeout", "RequestTimeTooSkewed"} or isinstance(
        exc, (TimeoutError, ConnectionError)
    ):
        return "transient_transport"
    if status in {500, 502, 503, 504}:
        return "transient_transport"
    return "unknown"


class S3ObjectStore:
    def __init__(
        self,
        *,
        bucket: str,
        endpoint_url: str | None = None,
        region_name: str | None = None,
        access_key_id: str | None = None,
        secret_access_key: str | None = None,
        prefix: str = "",
        signature_version: str = "s3",
        addressing_style: str = "auto",
    ) -> None:
        try:
            import boto3
            from botocore.config import Config
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise RuntimeError("Install laclaugpt-data-collection[distributed] for S3") from exc
        self.bucket = bucket
        self.prefix = prefix.strip("/")
        self.signature_version = signature_version
        self.addressing_style = addressing_style
        self._client = boto3.client(
            "s3",
            endpoint_url=endpoint_url or None,
            region_name=region_name or None,
            aws_access_key_id=access_key_id or None,
            aws_secret_access_key=secret_access_key or None,
            config=Config(
                signature_version=signature_version,
                # CSC Allas (Ceph-backed S3) rejects the streaming checksums modern
                # botocore attaches by default: every PUT fails with a bare 400
                # InvalidArgument / MissingContentLength while list/head/get still
                # work, so a broken client looks healthy until the first write.
                # tools/upload_media_to_allas.py documents this and pins the same
                # value; the shared store must too, or the media worker (#233) can
                # never upload a video to Allas.
                request_checksum_calculation="when_required",
                s3={"addressing_style": addressing_style},
            ),
        )

    def _key(self, key: str) -> str:
        clean = key.lstrip("/")
        return f"{self.prefix}/{clean}" if self.prefix else clean

    def put_bytes(
        self,
        key: str,
        payload: bytes,
        *,
        content_type: str = "application/octet-stream",
        metadata: dict[str, str] | None = None,
        verify: bool = True,
    ) -> str:
        """Upload an object and, by default, confirm it actually landed.

        Issue #233 criterion 5 asks that an upload be *verified* and that a failure
        be *actionable*. A bare `put_object` returning without raising proves only
        that the request was accepted -- and CSC Allas is Ceph-backed, where a
        response can be lost or a truncated body accepted. So the object's size is
        read back and compared with what was sent. `verify=False` exists for a store
        that does not implement HeadObject; the default is on.

        A failure raises `ObjectStoreError` carrying a `reason` a cron operator can
        act on, rather than a bare botocore traceback.
        """
        resolved = self._key(key)
        try:
            self._client.put_object(
                Bucket=self.bucket,
                Key=resolved,
                Body=payload,
                ContentType=content_type,
                Metadata=metadata or {},
            )
        except Exception as exc:  # noqa: BLE001 - classified below
            raise ObjectStoreError(
                f"upload failed for {resolved}: {exc}",
                reason=classify_object_store_failure(exc),
            ) from exc

        if verify:
            try:
                head = self._client.head_object(Bucket=self.bucket, Key=resolved)
            except Exception as exc:  # noqa: BLE001 - classified below
                raise ObjectStoreError(
                    f"upload not verifiable for {resolved}: {exc}",
                    reason=classify_object_store_failure(exc),
                ) from exc
            landed = head.get("ContentLength")
            if landed is not None and int(landed) != len(payload):
                raise ObjectStoreError(
                    f"upload truncated for {resolved}: sent {len(payload)} bytes, "
                    f"store reports {landed}",
                    reason="truncated_upload",
                )
            recorded = (head.get("Metadata") or {}).get("sha256")
            if metadata and metadata.get("sha256") and recorded and recorded != metadata["sha256"]:
                raise ObjectStoreError(
                    f"upload checksum mismatch for {resolved}: "
                    f"metadata reports {recorded}",
                    reason="checksum_mismatch",
                )
        return f"s3://{self.bucket}/{resolved}"

    def put_text(
        self,
        key: str,
        payload: str,
        *,
        content_type: str = "text/plain; charset=utf-8",
    ) -> str:
        return self.put_bytes(key, payload.encode("utf-8"), content_type=content_type)


class RedisCoordinator:
    """Project-scoped coordination and control-plane facade."""

    def __init__(self, url: str, namespace: ProjectNamespace) -> None:
        try:
            import redis
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise RuntimeError("Install laclaugpt-data-collection[distributed] for Redis") from exc
        self._client = redis.Redis.from_url(url, decode_responses=True)
        self.namespace = namespace

    def ping(self) -> bool:
        return bool(self._client.ping())

    def acquire_once(self, resource: str, *, ttl_seconds: int = 3600) -> bool:
        key = self.namespace.redis_key("lock", resource)
        return bool(self._client.set(key, "1", nx=True, ex=ttl_seconds))

    def set_json(self, name: str, payload: str, *, ttl_seconds: int | None = None) -> None:
        self._client.set(self.namespace.redis_key("cache", name), payload, ex=ttl_seconds)

    def get(self, name: str) -> Any:
        return self._client.get(self.namespace.redis_key("cache", name))

    def set_control_document(
        self,
        key: str,
        payload: str,
        *,
        ttl_seconds: int | None = None,
    ) -> None:
        if not key.startswith(f"{self.namespace.redis_base}:"):
            raise ValueError("control document key is outside the configured project namespace")
        self._client.set(key, payload, ex=ttl_seconds)

    def get_control_document(self, key: str) -> str | None:
        if not key.startswith(f"{self.namespace.redis_base}:"):
            raise ValueError("control document key is outside the configured project namespace")
        return self._client.get(key)

    def publish_stream(
        self,
        name: str,
        fields: Mapping[str, str],
        *,
        maxlen: int = 100000,
    ) -> str:
        return str(
            self._client.xadd(
                self.namespace.stream_key(name),
                dict(fields),
                maxlen=maxlen,
                approximate=True,
            )
        )
