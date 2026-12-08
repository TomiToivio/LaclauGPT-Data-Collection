"""Regression tests for #629/#651: a re-collect must not erase merge provenance.

Observed on 2026-12-08: AI26 re-collected 22 articles that had been merged from
FI27 the night before, and the upsert replaced the whole document, dropping the
`merge` block and the `legacy_project_id` / `legacy_collection_id` metadata. The
record stayed correct as a record, but its study origin disappeared.

These tests pin the fix in `_preserve_downstream_sections`: merge state is
first-insertion provenance, like `source.collected_at`.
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


def _collector_record(collected_at: str, url: str = "https://example.invalid/synthetic/a") -> CanonicalRecord:
    return CanonicalRecord.model_validate(
        {
            "source_url": url,
            "source": {
                "platform": "rss",
                "created_at": "2026-01-01T00:00:00Z",
                "collected_at": collected_at,
                "raw_metadata": {"feed": "synthetic"},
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


def _mark_merged(doc: dict[str, Any]) -> None:
    doc["merge"] = {
        "target_study": "ai26",
        "source_study": "fi27",
        "source_collection": "fi27__records",
        "source_document_id": "65f0c0ffee",
        "merged_at": "2026-12-08T00:43:00+00:00",
        "run_id": "merge-fi27-into-ai26-20261208T004300Z",
        "tool": "merge-study-records/1",
    }
    doc["source"]["raw_metadata"].update(
        {"legacy_project_id": "fi27", "legacy_collection_id": "fi27"}
    )
    doc["provenance"].append(
        {"stage": "merge", "collector": "merge-study-records", "run_id": "merge-fi27-into-ai26-20261208T004300Z"}
    )


def test_recollect_keeps_merge_block_and_legacy_ids(store):
    assert store.upsert(_collector_record("2026-12-07T06:56:00Z")) is True
    _mark_merged(store._collection.docs[0])

    # AI26 re-collects the same article an hour later from its own feed row.
    assert store.upsert(_collector_record("2026-12-08T00:53:00Z")) is False
    doc = store._collection.docs[0]

    assert doc["merge"]["source_study"] == "fi27"
    assert doc["merge"]["run_id"] == "merge-fi27-into-ai26-20261208T004300Z"
    assert doc["source"]["raw_metadata"]["legacy_project_id"] == "fi27"
    assert doc["source"]["raw_metadata"]["legacy_collection_id"] == "fi27"
    assert doc["source"]["raw_metadata"]["feed"] == "synthetic"  # new metadata still wins
    assert any(e.get("stage") == "merge" for e in doc["provenance"])
    # First collection time is still the merged record's, not the recapture.
    assert doc["source"]["collected_at"] == "2026-12-07T06:56:00Z"


def test_unmerged_record_gets_no_phantom_merge(store):
    assert store.upsert(_collector_record("2026-12-08T00:00:00Z", "https://example.invalid/synthetic/b")) is True
    assert store.upsert(_collector_record("2026-12-08T01:00:00Z", "https://example.invalid/synthetic/b")) is False
    doc = store._collection.docs[0]
    assert "merge" not in doc
    assert "legacy_project_id" not in doc["source"]["raw_metadata"]
