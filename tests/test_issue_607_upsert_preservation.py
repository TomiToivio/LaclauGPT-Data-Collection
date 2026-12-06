"""Regression tests for issue #607 — re-collect must not destroy downstream work.

``MongoRecordStore.upsert`` writes with ``replace_one``. The collector's record has
empty ``analysis`` / ``review`` / ``human_readable`` sections because it does not
compute them, so a recapture replaced the whole document and erased:

* the ``analysis`` a downstream stage had written,
* the researcher's ``review`` (status and notes),
* ``source.collected_at`` — the *first* insertion time, overwritten by the latest.

These tests use a synthetic in-memory collection: no MongoDB, no network, no real
record. They are the "missing data" and "additive round trip" checks the issue asks
for, kept deliberately small.
"""
from __future__ import annotations

import sys
import types
from collections.abc import Mapping
from typing import Any

import pytest

from laclaugpt_data_collection.models import CanonicalRecord


class _Result:
    def __init__(self, upserted_id: Any) -> None:
        self.upserted_id = upserted_id


class _Collection:
    def __init__(self) -> None:
        self.docs: list[dict[str, Any]] = []

    def index_information(self) -> dict[str, Any]:
        return {}

    def create_index(self, *args: Any, **kwargs: Any) -> None:
        return None

    def find_one(self, query: Mapping[str, Any]) -> dict[str, Any] | None:
        for doc in self.docs:
            if all(doc.get(key) == value for key, value in query.items()):
                return doc
        return None

    def replace_one(self, query: Mapping[str, Any], payload: dict[str, Any], upsert: bool = False) -> _Result:
        for index, doc in enumerate(self.docs):
            if all(doc.get(key) == value for key, value in query.items()):
                self.docs[index] = payload
                return _Result(None)
        self.docs.append(payload)
        return _Result("inserted")


class _DB:
    def __init__(self) -> None:
        self.collections: dict[str, _Collection] = {}

    def __getitem__(self, name: str) -> _Collection:
        return self.collections.setdefault(name, _Collection())


class _Client:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.db = _DB()

    def __getitem__(self, name: str) -> _DB:
        return self.db


def _collector_record(collected_at: str) -> CanonicalRecord:
    """What the collector writes: content and source, no downstream sections."""
    return CanonicalRecord.model_validate(
        {
            "source_url": "https://example.invalid/synthetic/post-1",
            "source": {
                "platform": "rss",
                "created_at": "2026-01-01T00:00:00Z",
                "collected_at": collected_at,
                "raw_metadata": {"arena": "synthetic"},
            },
            "content": {"text": "Synthetic body"},
            "analysis": {},
            "review": {},
            "legacy": {},
        }
    )


@pytest.fixture()
def store(monkeypatch):
    fake_pymongo = types.ModuleType("pymongo")
    fake_pymongo.MongoClient = _Client
    monkeypatch.setitem(sys.modules, "pymongo", fake_pymongo)

    from laclaugpt_data_collection.storage.remote import MongoRecordStore

    return MongoRecordStore("mongodb://synthetic", "db", "coll", "ai26")


def test_recollect_preserves_analysis_review_and_first_collection_time(store):
    assert store.upsert(_collector_record("2026-01-01T10:00:00Z")) is True
    doc = store._collection.docs[0]

    # A downstream stage writes analysis; a researcher records a review.
    doc["analysis"] = {"summary": "ANALYSIS", "status": "ok"}
    doc["review"] = {"status": "CONFIRMED", "notes": "researcher note: keep me"}
    doc["human_readable"] = {"summary": "human summary"}

    # Two days later the same source is collected again.
    assert store.upsert(_collector_record("2026-01-03T10:00:00Z")) is False
    doc = store._collection.docs[0]

    assert doc["analysis"] == {"summary": "ANALYSIS", "status": "ok"}
    assert doc["review"] == {"status": "CONFIRMED", "notes": "researcher note: keep me"}
    assert doc["human_readable"]["summary"] == "human summary"
    # First insertion is immutable; the latest capture is not "when we first saw it".
    assert doc["source"]["collected_at"] == "2026-01-01T10:00:00Z"
    assert doc["source"]["first_collected_at"] == "2026-01-01T10:00:00Z"


def test_a_genuine_downstream_write_still_wins(store):
    """The preservation rule is "incoming empty -> keep existing", not "always keep existing"."""
    assert store.upsert(_collector_record("2026-01-01T10:00:00Z")) is True
    store._collection.docs[0]["analysis"] = {"summary": "OLD"}

    record = _collector_record("2026-01-01T10:00:00Z")
    record.analysis = {"summary": "NEW"}
    assert store.upsert(record) is False
    assert store._collection.docs[0]["analysis"] == {"summary": "NEW"}


def test_missing_sections_round_trip_without_inventing_values(store):
    """Nullable/absent metadata must not become fabricated content on the way through."""
    assert store.upsert(_collector_record("2026-01-01T10:00:00Z")) is True
    doc = store._collection.docs[0]
    assert doc["source"]["raw_metadata"] == {"arena": "synthetic"}
    # No analysis was written: the stored record says exactly that, nothing more.
    assert doc["analysis"] == {}
    assert doc["review"] == {}


def test_batch_recollect_preserves_downstream_sections(store):
    store.upsert_many([_collector_record("2026-01-01T10:00:00Z")])
    doc = store._collection.docs[0]
    doc["analysis"] = {"summary": "ANALYSIS"}
    doc["review"] = {"notes": "keep me"}
    doc["human_readable"] = {"summary": "human summary"}

    store.upsert_many(iter([_collector_record("2026-01-03T10:00:00Z")]))

    assert len(store._collection.docs) == 1
    doc = store._collection.docs[0]
    assert doc["analysis"] == {"summary": "ANALYSIS"}
    assert doc["review"] == {"notes": "keep me"}
    assert doc["human_readable"] == {"summary": "human summary"}
    assert doc["source"]["collected_at"] == "2026-01-01T10:00:00Z"
    assert doc["source"]["first_collected_at"] == "2026-01-01T10:00:00Z"
