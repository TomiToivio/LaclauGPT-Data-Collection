"""Offline regression tests for the X details repair (#680)."""
from __future__ import annotations

import importlib.util
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

PATH = Path(__file__).resolve().parents[1] / "scripts" / "backfill_ai26_x_details.py"
SPEC = importlib.util.spec_from_file_location("x_details_backfill", PATH)
assert SPEC and SPEC.loader
repair = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(repair)


def sample() -> dict:
    return {
        "_id": "synthetic",
        "project_id": "ai26",
        "collection_id": "ai26",
        "source_url": "https://x.example/status/123",
        "source": {"platform": "x", "collected_at": "2026-12-06T12:00:00Z",
                   "created_at": None, "raw_metadata": {"unix_timestamp": 0}},
        "content": {"text": ""},
        "raw_capture": {"payload": {"details": {
            "created_at_ms": 1796500800000, "full_text": "synthetic post",
        }}},
        "provenance": [],
        "analysis": {"retained": True},
    }


def test_derive_from_details_only() -> None:
    row = sample()
    fields = repair.repair_fields(row)
    assert fields == {"content.text": "synthetic post",
                      "source.raw_metadata.unix_timestamp": 1796500800,
                      "source.created_at": "2026-12-05T20:00:00Z"}
    assert row["content"]["text"] == ""


def test_preserve_nonempty_and_idempotent() -> None:
    row = sample()
    row["content"]["text"] = "existing"
    row["source"]["created_at"] = "existing timestamp"
    assert repair.repair_fields(row) == {"source.raw_metadata.unix_timestamp": 1796500800}
    row["source"]["raw_metadata"]["unix_timestamp"] = 1796500800
    assert repair.repair_fields(row) == {}


@pytest.mark.parametrize("value", [None, 0, True, 1796500800, "bad"])
def test_invalid_raw_timestamp(value: object) -> None:
    row = sample()
    row["raw_capture"]["payload"]["details"]["created_at_ms"] = value
    assert repair.repair_fields(row) == {}


def test_wrong_scope_and_missing_text() -> None:
    row = sample()
    row["project_id"] = "ep24"
    assert repair.repair_fields(row) == {}
    row = sample()
    row["source"]["collected_at"] = "2026-12-08T00:00:00Z"
    assert repair.repair_fields(row) == {}
    row = sample()
    row["raw_capture"]["payload"]["details"]["full_text"] = ""
    assert repair.repair_fields(row) == {}


def test_count_guard() -> None:
    with pytest.raises(ValueError, match="selection count"):
        repair.plan([sample()])
    assert repair.plan([]) == []
    assert len(repair.plan([sample() for _ in range(834)])) == 834


def test_atomic_adapter_preserves_downstream() -> None:
    from laclaugpt_data_collection.storage.remote import MongoRecordStore

    row = sample()
    store = MongoRecordStore.__new__(MongoRecordStore)
    store.project_id = "ai26"
    store._collection = Mock(name="collection")
    store._collection.name = "ai26__records"
    store._collection.update_one.return_value.modified_count = 1
    fields = repair.repair_fields(row)
    with patch("laclaugpt_data_collection.storage.remote.build_handoff", return_value={"revision": "new"}):
        assert store.apply_ai26_x_backfill(row, fields, {"run_id": "synthetic"})
    query, update = store._collection.update_one.call_args.args
    assert query["source"] == {"$eq": row["source"]}
    assert query["raw_capture"] == {"$eq": row["raw_capture"]}
    assert set(update["$set"]) == set(fields) | {"handoff"}
    assert update["$push"] == {"provenance": {"run_id": "synthetic"}}
    assert "analysis" not in update["$set"]
    with pytest.raises(ValueError, match="overwrite"):
        row["content"]["text"] = "nonempty"
        store.apply_ai26_x_backfill(row, fields, {})
