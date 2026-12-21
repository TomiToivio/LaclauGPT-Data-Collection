"""MongoDB document + lightweight graph + vector-capable record backend."""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from ..handoff import build_handoff
from ..models import CanonicalRecord, canonicalize_source_url
from ..source_record_compat import (
    SOURCE_RECORD_REQUIRED,
    SourceRecordContractError,
    to_source_record,
)
from .remote import _carry_forward_media_state, _routing_metadata, _run_id


class MongoRecordStore:
    """Canonical MongoDB persistence with bounded graph helpers.

    Data Collection preserves graph/vector enrichment but does not require or
    generate it. Downstream modules may write graph references under
    ``analysis.relationships`` and embeddings under ``analysis.embeddings``.
    """

    def __init__(
        self,
        uri: str,
        database: str,
        collection: str,
        project_id: str,
        *,
        connect_timeout_ms: int = 2000,
        graph_max_depth: int = 3,
        client_factory: Any | None = None,
        machine: str = "",
        source_contract: bool = False,
    ) -> None:
        if not uri:
            raise RuntimeError("MongoDB URI is required")
        if client_factory is None:
            try:
                from pymongo import MongoClient
            except ImportError as exc:  # pragma: no cover - optional dependency
                raise RuntimeError(
                    "Install laclaugpt-data-collection[distributed] for MongoDB"
                ) from exc
            client_factory = MongoClient
        self.source_contract = source_contract
        self.project_id = project_id
        self.graph_max_depth = max(0, graph_max_depth)
        self._machine = machine
        self._client = client_factory(uri, serverSelectionTimeoutMS=connect_timeout_ms)
        self._database = self._client[database]
        self._collection = self._database[collection]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        self._collection.create_index(
            [("project_id", 1), ("collection_id", 1), ("source_url", 1)],
            unique=True,
            name="routing_source_unique",
        )
        self._collection.create_index([("project_id", 1)], name="project_id")
        self._collection.create_index([("collection_id", 1)], name="collection_id")
        self._collection.create_index([("arena", 1)], name="arena")
        self._collection.create_index(
            [("analysis.relationships.targets", 1)], name="relationship_targets"
        )
        self._collection.create_index(
            [("analysis.embeddings.model", 1)], name="embedding_model"
        )

    def ping(self) -> bool:
        self._client.admin.command("ping")
        return True

    def capabilities(self) -> dict[str, Any]:
        """Expose available features without making vector search a requirement."""
        info: dict[str, Any] = {"mongodb": True, "graph_lookup": True, "vector_search": False}
        try:
            build = self._database.command("buildInfo")
            version = str(build.get("version", ""))
            info["version"] = version
            # Native vector search depends on deployment/tier/index configuration.
            # Presence is therefore reported conservatively and can be overridden by
            # downstream feature detection rather than assumed from version alone.
            info["vector_search"] = False
        except Exception:
            info["version"] = "unknown"
        return info

    def _stamp_machine(self, record: CanonicalRecord) -> None:
        """Make the host marker authoritative and keep the writer's claim beside it (#503).

        Issue #494 established that every persisted record must name its host. Issue #503 showed the
        next problem: the label could disagree with the machine that actually ran. One host synced
        13,149 rows carrying both ``laptop`` and ``custom`` — its configured ``LACLAUGPT_MACHINE`` —
        so an audit keyed on ``machine`` could not trust it.

        Precedence: the runtime setting of the store doing the write is authoritative, because it is
        the only value that describes the machine the record was actually written from. Whatever an
        older build put there is preserved as ``machine_reported``, so nothing is lost and a
        disagreement stays visible instead of being overwritten in silence.
        """
        if not self._machine:
            return
        if not record.provenance:
            return
        for provenance in record.provenance:
            reported = str(provenance.metadata.get("machine") or "")
            if reported and reported != self._machine:
                provenance.metadata["machine_reported"] = reported
            provenance.metadata["machine"] = self._machine

    def _payload(self, record: CanonicalRecord) -> dict[str, Any]:
        self._stamp_machine(record)
        payload = record.model_dump(mode="json")
        collection_id, arena = _routing_metadata(record, self.project_id)
        payload["project_id"] = self.project_id
        payload["collection_id"] = collection_id
        payload["arena"] = arena
        payload["handoff"] = build_handoff(
            payload, project_id=self.project_id, run_id=_run_id(record)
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

        Carries resolved media back-references forward so a re-ingest cannot wipe
        an ``object_ref`` the media worker already wrote (issue #210).
        """
        existing = self._collection.find_one(self._query(record))
        payload = self._payload(record)
        if existing:
            _carry_forward_media_state(payload, existing)
        if self.source_contract:
            # Add the interchange fields alongside the canonical sections. Never replace
            # downstream analysis, human notes or first insertion time on re-collection.
            if not (record.source.created_at_iso or record.source.created_at):
                raise SourceRecordContractError("post timestamp required for source storage")
            source = to_source_record(CanonicalRecord.model_validate({
                **record.model_dump(), "content": payload["content"]
            }), project=self.project_id)
            if not source["source_json"] or not source["source_id"]:
                raise SourceRecordContractError("raw JSON and a platform ID are required")
            payload.update(source)
            initial = {k: payload.pop(k) for k in (
                "analysis", "review", "source_added_date", "source_researcher_note"
            )}
            initial["source_added_date"] = source["source_updated_date"]
            result = self._collection.update_one(
                self._query(record), {"$set": payload, "$setOnInsert": initial}, upsert=True
            )
            return result.upserted_id is not None
        self._collection.replace_one(self._query(record), payload, upsert=True)
        return existing is None

    def upsert_many(self, records: Iterable[CanonicalRecord]) -> None:
        if self.source_contract:
            for record in records:
                self.upsert(record)
            return
        try:
            from pymongo import ReplaceOne
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError("Install laclaugpt-data-collection[distributed] for MongoDB") from exc
        operations = [
            ReplaceOne(self._query(record), self._payload(record), upsert=True)
            for record in records
        ]
        if operations:
            self._collection.bulk_write(operations, ordered=False)

    def contains(self, source_url: str, *, collection_id: str | None = None) -> bool:
        identity = canonicalize_source_url(source_url)
        query: dict[str, Any] = {"source_url": identity, "project_id": self.project_id}
        if collection_id:
            query["collection_id"] = collection_id
        return self._collection.find_one(query, {"_id": 1}) is not None

    def graph_lookup(
        self,
        source_url: str,
        *,
        max_depth: int | None = None,
        relationship_path: str = "analysis.relationships.targets",
    ) -> list[dict[str, Any]]:
        """Traverse URI references in the same canonical collection using $graphLookup."""
        depth = self.graph_max_depth if max_depth is None else max(0, min(max_depth, self.graph_max_depth))
        pipeline = [
            {"$match": {"project_id": self.project_id, "source_url": canonicalize_source_url(source_url)}},
            {
                "$graphLookup": {
                    "from": self._collection.name,
                    "startWith": f"${relationship_path}",
                    "connectFromField": relationship_path,
                    "connectToField": "source_url",
                    "as": "related_records",
                    "maxDepth": depth,
                    "depthField": "graph_depth",
                    "restrictSearchWithMatch": {"project_id": self.project_id},
                }
            },
        ]
        return list(self._collection.aggregate(pipeline))

    @staticmethod
    def from_document(document: dict[str, Any]) -> CanonicalRecord:
        return CanonicalRecord.model_validate(
            {
                key: value
                for key, value in document.items()
                if key not in set(SOURCE_RECORD_REQUIRED) - {"source_url"}
                and key not in {"_id", "project_id", "collection_id", "arena", "handoff"}
            }
        )

    @staticmethod
    def analysis_document(document: dict[str, Any]) -> dict[str, Any]:
        """Export the Analysis 1.2 shape, retaining Collection-only evidence in legacy."""
        data = MongoRecordStore.from_document(document).model_dump(mode="json")
        extension = {
            field: data.pop(field) for field in
            ("fixture_version", "source_units", "alignments", "tags", "tag_evidence")
            if field in data
        }
        created = data["source"].pop("created_at_iso", None)
        if created:
            extension["created_at_iso"] = created
            if not data["source"].get("created_at"):
                data["source"]["created_at"] = created
        if "collection_extensions" in data["legacy"]:
            raise SourceRecordContractError("reserved extension namespace already present")
        data["legacy"]["collection_extensions"] = extension
        return data
