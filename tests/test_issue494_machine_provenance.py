"""Every persisted record must carry its host, whichever writer produced it (#494).

On 2026-11-30 the three-host audit found that 29 of 53 records written that day had no
``provenance.metadadata.machine``: the arxiv client and part of the Bluesky collection did not pass
through the distributed sink, which was the only place that stamped a host. Attribution cannot be
reconstructed after the fact, so the guarantee belongs where every writer meets: the store payload.
"""

from __future__ import annotations

from typing import Any

from laclaugpt_data_collection.models import CanonicalRecord
from laclaugpt_data_collection.storage.mongodb import MongoRecordStore


class _Collection:
    def __init__(self) -> None:
        self.docs: dict[tuple, dict[str, Any]] = {}

    def find_one(self, query: dict[str, Any]) -> dict[str, Any] | None:
        return self.docs.get(tuple(sorted(query.items())))

    def replace_one(self, query: dict[str, Any], payload: dict[str, Any], upsert: bool) -> None:
        self.docs[tuple(sorted(query.items()))] = payload

    def create_index(self, *_args: Any, **_kwargs: Any) -> None:
        return None


class _Database(dict):
    def __init__(self, collection: _Collection) -> None:
        super().__init__()
        self._collection = collection

    def __getitem__(self, name: str) -> _Collection:
        return self._collection


class _Client:
    def __init__(self, collection: _Collection) -> None:
        self._database = _Database(collection)

    def __getitem__(self, name: str) -> _Database:
        return self._database


def _store(machine: str) -> tuple[MongoRecordStore, _Collection]:
    collection = _Collection()
    store = MongoRecordStore(
        "mongodb://unused",
        "ai26",
        collection="ai26__records",
        project_id="ai26",
        client_factory=lambda *_a, **_k: _Client(collection),
        machine=machine,
    )
    return store, collection


def _record(machine: str | None = None) -> CanonicalRecord:
    return CanonicalRecord.model_validate(
        {
            "source_url": "https://example.org/a",
            "source": {"platform": "rss"},
            "content": {"text": "Collected text."},
            "provenance": [
                {
                    "stage": "collection",
                    "metadata": {} if machine is None else {"machine": machine},
                }
            ],
        }
    )


def _payload(store: MongoRecordStore, collection: _Collection, record: CanonicalRecord) -> dict:
    store.upsert(record)
    return next(iter(collection.docs.values()))


def test_the_store_stamps_a_missing_host() -> None:
    store, collection = _store("linux-server")
    payload = _payload(store, collection, _record())
    assert payload["provenance"][0]["metadata"]["machine"] == "linux-server"


def test_a_disagreeing_label_is_kept_beside_the_authoritative_one() -> None:
    """#503: the runtime setting wins, the writer's claim survives as machine_reported."""
    store, collection = _store("linux-server")
    payload = _payload(store, collection, _record(machine="custom"))
    metadata = payload["provenance"][0]["metadata"]
    assert metadata["machine"] == "linux-server"
    assert metadata["machine_reported"] == "custom"


def test_an_agreeing_label_does_not_grow_a_second_field() -> None:
    store, collection = _store("linux-server")
    payload = _payload(store, collection, _record(machine="linux-server"))
    metadata = payload["provenance"][0]["metadata"]
    assert metadata["machine"] == "linux-server"
    assert "machine_reported" not in metadata


def test_a_store_without_a_machine_leaves_the_record_alone() -> None:
    store, collection = _store("")
    payload = _payload(store, collection, _record())
    assert "machine" not in payload["provenance"][0]["metadata"]
