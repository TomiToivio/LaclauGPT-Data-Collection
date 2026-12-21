"""Distributed mirror for canonical browser captures.

MongoDB is durable canonical record state, S3/Allas stores raw capture objects,
and Redis carries only lightweight coordination references. Local CollectionStore
persistence remains in place as a recovery/debug fallback during the pilot.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .config import Settings
from .deployment import validate_profile
from .handoff import build_handoff
from .media_state import MongoMediaStateStore
from .models import CanonicalRecord, CollectionProvenance
from .storage.remote import (
    MongoRecordStore,
    ObjectStoreError,
    RedisCoordinator,
    S3ObjectStore,
)

HOLLOW_RECORD_REASON = "hollow_record"


class HollowRecordError(ValueError):
    """A capture that carried only a source URL, raised at the persistence boundary.

    Issue #322: 1,703 rows reached `ai26__records` with a real X post URL and nothing
    else because the writer that accepted them had no way to say no. The evidence rule
    itself lives at the raise site in :meth:`DistributedCaptureSink.ingest_with_status`,
    which every writer goes through (Firefox mirror, JSONL sync, Laskin phase 1, browser
    server).

    Subclassing ``ValueError`` keeps existing callers that treat a refused write as a
    value error working. The added fields are what make the refusal *reportable*: a
    caller can name the source it was reading and the URL in its per-source report,
    instead of surfacing a bare "hollow capture" line that no reader can trace back to
    a source.
    """

    def __init__(self, *, source: str = "", source_url: str = "", collection_id: str = "") -> None:
        self.reason = HOLLOW_RECORD_REASON
        self.source = source or "<unnamed>"
        self.source_url = source_url
        self.collection_id = collection_id
        # The URL goes first and the message stays short on purpose: per-line and
        # per-source reports truncate the text (180 characters in `distributed-sync`),
        # and a refusal whose URL was cut off cannot be traced back to the row.
        super().__init__(
            f"refusing hollow capture: {source_url or '<no source_url>'} has no text, "
            "raw payload/ref or media; source_url alone is not a collected record "
            f"(source {self.source!r}, collection {collection_id or 'unknown'})"
        )


#: Object-store failures that must not destroy a record. The canonical row still belongs in MongoDB;
#: the raw object can be uploaded on a later pass, because RSS and Bluesky re-emit their windows.
DEFERRABLE_RAW_REASONS = frozenset({"quota_exhausted", "transient_transport"})


def stamp_machine(metadata: dict[str, Any], machine: str) -> None:
    """Make the runtime machine label authoritative, keeping any earlier one (issue #503).

    An older build could write a different label into the same corpus — one host reported both
    ``laptop`` and ``custom`` — so a per-host audit keyed on ``machine`` cannot be trusted. The
    label this process runs as wins; the one already recorded is preserved beside it, keeping the
    discrepancy visible instead of silently overwritten.
    """
    recorded = metadata.get("machine")
    if recorded and recorded != machine:
        # One name for this evidence across the writers: the storage adapter keeps the same
        # `machine_reported` key, so an audit reads one field and not two.
        metadata.setdefault("machine_reported", recorded)
    metadata["machine"] = machine


class DistributedCaptureSink:
    """Mirror one canonical collection record into the shared distributed plane."""

    def __init__(self, settings: Settings) -> None:
        problems = validate_profile(settings)
        if problems:
            raise ValueError("invalid distributed configuration: " + "; ".join(problems))
        if not settings.distributed_requested:
            raise ValueError("distributed capture sink requires distributed backends")

        self.settings = settings
        namespace = settings.distributed_namespace
        self.records = MongoRecordStore(
            settings.mongodb_uri,
            settings.mongodb_database,
            collection=namespace.mongo_collection("records"),
            project_id=settings.project_id,
            **({"source_contract": True} if settings.mongodb_source_contract else {}),
        )
        self.objects = (
            S3ObjectStore(
                bucket=settings.s3_bucket,
                endpoint_url=settings.effective_s3_endpoint,
                region_name=settings.s3_region,
                access_key_id=settings.effective_s3_access_key,
                secret_access_key=settings.effective_s3_secret_key,
                prefix=f"{settings.s3_prefix_root}/{settings.project_id}",
                signature_version=settings.s3_signature_version,
                addressing_style=settings.s3_addressing_style,
            )
            if settings.object_backend == "s3" and not settings.ai26_text_only
            else None
        )
        self.redis = (
            RedisCoordinator(settings.redis_url, namespace)
            if settings.messaging_backend == "redis"
            else None
        )
        # #568: the TikTok pilot has a media lifecycle that is broader than the
        # canonical row.  Keep it in MongoDB next to the records so a record and a
        # captured video can be linked in either arrival order, and so a restart
        # does not lose a verified object reference.
        self.media_state = (
            MongoMediaStateStore(
                settings.mongodb_uri,
                settings.mongodb_database,
                namespace.mongo_collection("media"),
                project_id=settings.project_id,
            )
            if settings.ai26_tiktok_pilot
            else None
        )
        self.notification_errors: list[str] = []
        #: Raw objects that could not be uploaded this pass (issue #396). Reported by the cycle.
        self.pending_raw_uploads = 0

    def assert_private_config(self, study_config: str | Path) -> Path:
        """Require distributed study config to live in an ignored runtime config root.

        ``LACLAUGPT_PRIVATE_CONFIG_DIR`` remains the explicit private root.  The
        repository's documented ``data/config`` directory is also accepted because
        the whole ``data/`` tree is gitignored and is the standard localhost runtime
        location used by the AI26 setup guide and wrappers.
        """
        private_root = self.settings.private_config_dir
        if private_root is None:  # validate_profile should already reject this
            raise ValueError("LACLAUGPT_PRIVATE_CONFIG_DIR is required")

        candidate = Path(study_config).expanduser().resolve()
        if not candidate.is_file():
            raise ValueError(f"study config does not exist: {candidate}")

        roots = {
            private_root.expanduser().resolve(),
            self.settings.data_path("config").expanduser().resolve(),
        }
        for root in roots:
            try:
                candidate.relative_to(root)
                return candidate
            except ValueError:
                continue

        allowed = ", ".join(str(root) for root in sorted(roots, key=str))
        raise ValueError(
            "distributed study config must live below an ignored runtime config root "
            f"(LACLAUGPT_PRIVATE_CONFIG_DIR or data/config); allowed roots: {allowed}"
        )

    def _merge_media_state(self, record: CanonicalRecord, collection_id: str) -> None:
        """Attach verified objects to refs before the canonical row is written.

        The URL is the stable join key: the browser can deliver the API envelope and
        the video bytes in either order, and signed media URLs may expire before a
        later cron pass.  A verified state document carries the Allas URI and SHA-256,
        so the handoff becomes ``ready`` only after that link is real.
        """
        if self.media_state is None:
            return
        for ref in record.content.media_references:
            if ref.object_ref or not ref.url:
                continue
            state = self.media_state.find(collection_id, ref.url)
            if not state or state.get("status") != "verified":
                continue
            ref.object_ref = str(state.get("object_ref") or "")
            ref.checksum = str(state.get("sha256") or "")
            ref.metadata["byte_size"] = state.get("byte_size")
            ref.metadata["mime_type"] = str(state.get("mime_type") or "")
            ref.metadata["download_status"] = "completed"

    def _ensure_pending_media(self, record: CanonicalRecord, collection_id: str) -> None:
        """Make an unresolved media reference visible in MongoDB before bytes arrive."""
        if self.media_state is None:
            return
        for position, ref in enumerate(record.content.media_references):
            if ref.object_ref or not ref.url:
                continue
            self.media_state.ensure_pending(
                collection_id=collection_id,
                platform=str(record.source.platform or ""),
                source_id=str(record.source_url or ""),
                media_index=int(ref.media_index if ref.media_index is not None else position),
                url=ref.url,
            )

    def link_captured_media(self, job: Any, captured: dict[str, Any]) -> None:
        """Persist a verified browser capture and link it to an existing Mongo row.

        Called from the capture server immediately after the Allas upload.  The local
        canonical JSONL is a recovery fallback; MongoDB is the shared source of truth,
        so a video that arrives after its metadata row is linked here rather than
        waiting for the next hourly media cycle.
        """
        if self.media_state is None:
            return
        collection_id = str(getattr(job, "collection_id", "") or self.settings.project_id)
        self.media_state.record_verified(
            collection_id=collection_id,
            platform=str(getattr(job, "platform", "") or ""),
            source_id=str(getattr(job, "source_id", "") or ""),
            media_index=int(getattr(job, "media_index", 0) or 0),
            url=str(getattr(job, "url", "") or ""),
            media_key=str(getattr(job, "media_key", "") or ""),
            object_ref=str(captured.get("local_path") or ""),
            sha256=str(captured.get("sha256") or ""),
            byte_size=int(captured.get("byte_size") or 0),
            mime_type=str(captured.get("mime_type") or ""),
        )
        self.records.link_media_reference(
            collection_id=collection_id,
            source_id=str(getattr(job, "source_id", "") or ""),
            media_index=int(getattr(job, "media_index", 0) or 0),
            url=str(getattr(job, "url", "") or ""),
            object_ref=str(captured.get("local_path") or ""),
            sha256=str(captured.get("sha256") or ""),
            byte_size=int(captured.get("byte_size") or 0),
            mime_type=str(captured.get("mime_type") or ""),
        )

    def record_media_failure(self, *, collection_id: str, url: str, reason: str) -> None:
        if self.media_state is not None and url:
            self.media_state.record_failed(
                collection_id=collection_id or self.settings.project_id,
                url=url,
                reason=reason,
            )

    def _raw_object(self, record: CanonicalRecord) -> str:
        payload = record.raw_capture.payload
        if payload is None:
            return record.raw_capture.ref or ""
        encoded = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        ).encode("utf-8")
        digest = hashlib.sha256(encoded).hexdigest()
        key = f"runs/{self.settings.run_id}/raw/{digest}.json"
        record.raw_capture.checksum = f"sha256:{digest}"
        if self.objects is None:
            # MongoDB retains the raw JSON payload; no Allas dependency for text capture.
            return record.raw_capture.ref or ""
        uri = self.objects.put_bytes(key, encoded, content_type="application/json")
        record.raw_capture.ref = uri
        return uri

    def _publish(self, name: str, fields: dict[str, Any]) -> None:
        """Publish best-effort coordination after durable persistence.

        Redis messaging is optional in Phase 1. A missing or failed event must never
        invalidate a record that MongoDB has already accepted; Analysis can recover
        by polling the durable record collection.
        """
        if self.redis is None:
            return
        try:
            self.redis.publish_stream(name, fields)
        except Exception as exc:  # coordination failure is non-fatal by contract
            self.notification_errors.append(f"{name}: {exc}")

    def ingest(self, record_data: dict[str, Any]) -> CanonicalRecord:
        """Persist idempotently and publish lightweight collection/handoff events.

        Returns the canonical record. Callers that must distinguish a new
        document from a re-write should use :meth:`ingest_with_status`
        (issue #222).
        """
        record, _ = self.ingest_with_status(record_data)
        return record

    def ingest_with_status(self, record_data: dict[str, Any]) -> tuple[CanonicalRecord, bool]:
        """Persist one record; return ``(record, created)``.

        ``created`` is True when the store held no document for this identity
        before the write. Issue #222: a cycle must distinguish corpus growth
        (``created``) from sync operations (every write), because RSS re-emits
        its current window hourly and the raw upsert count over-reports growth.
        """
        collection_id = str(record_data.get("collection_id") or self.settings.project_id)
        arena = str(record_data.get("arena") or "")
        canonical_data = {
            key: value for key, value in record_data.items() if key in CanonicalRecord.model_fields
        }
        # #505 briefly wrote the markers outside the canonical metadata map.
        # Migrate those JSONL envelopes in memory before strict model validation.
        source = dict(canonical_data.get("source") or {})
        if "unattributed" in source or "observed_handle" in source:
            metadata = dict(source.get("raw_metadata") or {})
            for key in ("unattributed", "observed_handle"):
                if key in source:
                    value = source.pop(key)
                    if source.get("platform") == "x":
                        metadata.setdefault(key, value)
            source["raw_metadata"] = metadata
            canonical_data["source"] = source
        record = CanonicalRecord.model_validate(canonical_data)
        # #568: merge a verified media object before validating the record's
        # evidence, and register pending media for every unresolved reference.
        # This is what makes the MongoDB row immediately say "video pending" even
        # when the browser has not delivered the bytes yet.
        if self.media_state is not None:
            self._merge_media_state(record, collection_id)
            self._ensure_pending_media(record, collection_id)
        # #322: refuse URL-only placeholders before touching S3, Mongo or Redis.
        has_text = bool((record.content.text or "").strip())
        has_raw = record.raw_capture.preserved
        has_media = bool(record.content.media_references or record.content.file_references)
        if not (has_text or has_raw or has_media):
            raise HollowRecordError(
                # Name the configured source when the record knows one, otherwise the
                # collection: a platform-less row has nothing else to identify it by.
                source=str(record.source.platform or "") or collection_id,
                source_url=str(record.source_url or ""),
                collection_id=collection_id,
            )
        raw_ref = ""
        raw_deferred = ""
        try:
            raw_ref = self._raw_object(record)
        except ObjectStoreError as exc:
            # Issue #396: on 2026-10-28 an exhausted Allas quota made every raw upload fail, and
            # because the upload happened *before* the Mongo upsert, each collected record was
            # discarded. Capture must degrade, not vanish: keep the record, record why the raw
            # object is missing, and let a later pass upload it (RSS and Bluesky re-emit windows).
            if exc.reason not in DEFERRABLE_RAW_REASONS:
                raise
            raw_deferred = exc.reason
            self.pending_raw_uploads += 1

        if not record.provenance:
            record.provenance.append(CollectionProvenance())
        for provenance in record.provenance:
            if not provenance.run_id:
                provenance.run_id = self.settings.run_id
            provenance.metadata.setdefault("project_id", self.settings.project_id)
            provenance.metadata.setdefault("collection_id", collection_id)
            if arena:
                provenance.metadata.setdefault("arena", arena)
            stamp_machine(provenance.metadata, self.settings.machine)
            if raw_deferred:
                provenance.metadata.setdefault("raw_capture_pending", raw_deferred)
            provenance.metadata.setdefault("execution", self.settings.execution)
        record.source.raw_metadata.setdefault("collection_id", collection_id)
        if arena:
            record.source.raw_metadata.setdefault("arena", arena)

        created = self.records.upsert(record)
        common = {
            "project_id": self.settings.project_id,
            "collection_id": collection_id,
            "arena": arena,
            "run_id": self.settings.run_id,
            "source_url": record.source_url,
            "record_collection": self.settings.distributed_namespace.mongo_collection("records"),
        }
        self._publish("collected", {**common, "raw_ref": raw_ref})

        handoff = build_handoff(
            record.model_dump(mode="json"),
            project_id=self.settings.project_id,
            run_id=self.settings.run_id,
        )
        if handoff["status"] == "ready":
            self._publish(
                "analysis-ready",
                {
                    **common,
                    "handoff_key": str(handoff["handoff_key"]),
                    "revision": str(handoff["revision"]),
                    "published_at": str(handoff.get("published_at") or ""),
                    "source_priority": str(handoff["source_priority"]),
                },
            )
        return record, created

    def smoke_check(self) -> dict[str, str]:
        """Verify the control-plane dependencies without exposing credentials."""
        return {
            "project_id": self.settings.project_id,
            "run_id": self.settings.run_id,
            "redis": (
                "disabled" if self.redis is None else ("ok" if self.redis.ping() else "failed")
            ),
            "mongodb_collection": self.settings.distributed_namespace.mongo_collection("records"),
            "s3_bucket": "" if self.settings.ai26_text_only else self.settings.s3_bucket,
            "object_store": "disabled" if self.objects is None else "configured",
            "s3_prefix": f"{self.settings.s3_prefix_root}/{self.settings.project_id}",
        }
