"""Regression tests for #901: ai26__records timestamp-sorted reads.

Observed 2026-12-12: a "latest records" query against `ai26__records` took
~11.5 s on the shared MongoDB server when the collection had no index usable
for timestamp-sorted reads. The schema stores timestamps at the nested
`source.created_at` path, so sorting on it was a full collection scan.

These tests pin the product-side fix: `MongoRecordStore` declares a non-unique
index on `source.created_at` so source-timestamp-ordered reads are index-backed.
"""
from __future__ import annotations

from typing import Any

import pymongo
import pytest

from laclaugpt_data_collection.storage.remote import MongoRecordStore


class FakeCollection:
    def __init__(self) -> None:
        self.indexes: list[tuple[Any, dict[str, Any]]] = []
        self.dropped: list[str] = []

    def index_information(self) -> dict[str, Any]:
        return {}

    def drop_index(self, name: str) -> None:
        self.dropped.append(name)

    def create_index(self, fields: Any, **kwargs: Any) -> None:
        self.indexes.append((fields, kwargs))


class FakeClient:
    def __init__(self) -> None:
        self._db = _FakeDatabase()

    def __getitem__(self, name: str) -> "_FakeDatabase":
        return self._db


class _FakeDatabase:
    def __init__(self) -> None:
        self.collection = FakeCollection()

    def __getitem__(self, name: str) -> FakeCollection:
        return self.collection


@pytest.fixture()
def fake_client(monkeypatch: pytest.MonkeyPatch) -> FakeClient:
    client = FakeClient()
    monkeypatch.setattr(pymongo, "MongoClient", lambda uri: client)
    return client


def _named_indexes(client: FakeClient) -> dict[str, tuple[Any, dict[str, Any]]]:
    return {
        str(kwargs.get("name")): (fields, kwargs)
        for fields, kwargs in client._db.collection.indexes
    }


def test_mongo_record_store_declares_source_created_at_index(
    fake_client: FakeClient,
) -> None:
    """The #901 index must be part of the normal record-store setup."""
    _ = MongoRecordStore(
        uri="mongodb://fake",
        database="ai26",
        collection="ai26__records",
        project_id="ai26",
    )
    indexes = _named_indexes(fake_client)
    assert "source_created_at" in indexes
    fields = dict(indexes["source_created_at"][0])
    assert fields == {"source.created_at": 1}


def test_source_created_at_index_is_non_unique(fake_client: FakeClient) -> None:
    """The timestamp index is a read index; uniqueness is not in scope."""
    _ = MongoRecordStore(
        uri="mongodb://fake",
        database="ai26",
        collection="ai26__records",
        project_id="ai26",
    )
    _, kwargs = _named_indexes(fake_client)["source_created_at"]
    assert kwargs.get("unique") is not True