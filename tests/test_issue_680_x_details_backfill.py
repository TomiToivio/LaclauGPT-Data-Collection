"""Tests for the X details backfill (#680).

Synthetic payloads only: no MongoDB, no network, no real post.
"""
from __future__ import annotations

import importlib.util
import pathlib

MODULE_PATH = pathlib.Path(__file__).resolve().parents[1] / "tools" / "backfill_x_details_fields.py"
spec = importlib.util.spec_from_file_location("backfill_x_details", MODULE_PATH)
backfill = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(backfill)


def _payload(text="Synthetic post body", created_ms=1730376294000):
    return {"details": {"full_text": text, "created_at_ms": created_ms}}


def _record(*, text="", created_at=None, unix=0, payload=None, platform="x"):
    return {
        "_id": "synthetic-1",
        "source_url": "https://x.com/synthetic/status/1",
        "source": {
            "platform": platform,
            "created_at": created_at,
            "raw_metadata": {"unix_timestamp": unix},
        },
        "content": {"text": text},
        "raw_capture": {"payload": payload if payload is not None else _payload()},
        "provenance": [],
    }


def test_derive_reads_details_and_converts_epoch_ms_to_utc_iso():
    derived = backfill.derive(_payload("hello", 1730376294000))
    assert derived is not None
    assert derived["text"] == "hello"
    assert derived["unix_timestamp"] == 1730376294000
    assert derived["created_at"].startswith("2024-10-31T12:04:54")


def test_derive_rejects_missing_or_broken_details():
    assert backfill.derive(None) is None
    assert backfill.derive({}) is None
    assert backfill.derive({"details": {"full_text": "   ", "created_at_ms": 1}}) is None
    assert backfill.derive({"details": {"full_text": "x", "created_at_ms": 0}}) is None
    assert backfill.derive({"details": {"full_text": "x", "created_at_ms": "nope"}}) is None


def test_plan_fills_only_empty_fields():
    update = backfill.plan_update(_record(), run_id="run-1", now="2026-12-08T00:00:00+00:00")
    assert update is not None
    assert update["$set"]["content.text"] == "Synthetic post body"
    assert update["$set"]["source.raw_metadata.unix_timestamp"] == 1730376294000
    assert update["$set"]["source.created_at"].startswith("2024-10-31T12:04:54")
    entry = update["$push"]["provenance"]
    assert entry["run_id"] == "run-1"
    assert entry["stage"] == "backfill"
    assert entry["metadata"]["issue"] == 680


def test_plan_never_overwrites_a_non_empty_value():
    record = _record(
        text="already here",
        created_at="2026-12-06T00:00:00+00:00",
        unix=1730376294000,
    )
    # Everything is filled: nothing to repair.
    assert backfill.needs_repair(record) is False
    assert backfill.plan_update(record, run_id="run-2") is None


def test_plan_leaves_a_filled_field_alone_when_another_is_missing():
    record = _record(text="keep me", created_at=None, unix=0)
    update = backfill.plan_update(record, run_id="run-3", now="2026-12-08T00:00:00+00:00")
    assert update is not None
    assert "content.text" not in update["$set"]
    assert "source.created_at" in update["$set"]


def test_plan_skips_records_without_a_usable_payload():
    assert backfill.plan_update(_record(payload={}), run_id="run-4") is None


def test_non_x_records_are_ignored():
    record = _record(platform="rss", unix=0, payload=_payload())
    assert backfill.needs_repair(record) is False
