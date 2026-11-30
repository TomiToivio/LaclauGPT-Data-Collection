"""The two regression criteria #491 names, asserted rather than assumed.

The issue asks for tests of (a) *no object-store calls* and (b) *text persistence without Allas configuration*.
The merged implementation (#492) covers the behaviour, but its tests exercise the media runner and the
handoff, not the sink's object-store path — so a regression that constructed an S3 client again would still
pass. These tests close that: the object store is replaced by one that raises on construction, and the
record is followed from ingest to the stored document.

Synthetic fixtures; this repository is public and its tests carry no corpus.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from laclaugpt_data_collection import distributed_capture, raw_replay
from laclaugpt_data_collection.config import Settings
from laclaugpt_data_collection.distributed_capture import DistributedCaptureSink
from laclaugpt_data_collection.models import CanonicalRecord


class ForbiddenObjectStore:
    """Fails the test if anything constructs or uses an object store."""

    def __init__(self, *args: object, **kwargs: object) -> None:
        raise AssertionError("an AI26 text-only run must not construct an object store")

    def put_bytes(self, *args: object, **kwargs: object) -> str:  # pragma: no cover - never reached
        raise AssertionError("an AI26 text-only run must not upload")


class RecordingMongo:
    def __init__(self, uri: str, database: str, collection: str, project_id: str) -> None:
        self.uri = uri
        self.records: list[CanonicalRecord] = []

    def upsert(self, record: CanonicalRecord) -> bool:
        self.records.append(record)
        return True


class SilentRedis:
    def __init__(self, url: str, namespace: object) -> None:
        self.events: list[tuple[str, dict]] = []

    def ping(self) -> bool:
        return True

    def publish_stream(self, name: str, fields: dict, *, maxlen: int = 0) -> str:
        self.events.append((name, fields))
        return "1-0"


def allas_configured_settings(tmp_path: Path) -> Settings:
    """An AI26 profile that still carries full Allas settings, as a host migrating from the old policy does."""
    private = tmp_path / "private"
    private.mkdir()
    return Settings(
        _env_file=None,
        project_id="ai26",
        run_id="ai26-text-only-001",
        mongodb_uri="mongodb://example.invalid:27017",
        redis_url="redis://example.invalid:6379/0",
        messaging_backend="redis",
        object_backend="s3",
        s3_bucket="allas-not-used",
        s3_endpoint="https://allas.invalid",
        s3_access_key="not-used",
        s3_secret_key="replace-locally",
        private_config_dir=private,
    )


def build_sink(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> DistributedCaptureSink:
    monkeypatch.setattr(distributed_capture, "S3ObjectStore", ForbiddenObjectStore)
    monkeypatch.setattr(distributed_capture, "MongoRecordStore", RecordingMongo)
    monkeypatch.setattr(distributed_capture, "RedisCoordinator", SilentRedis)
    return DistributedCaptureSink(allas_configured_settings(tmp_path))


def text_record() -> CanonicalRecord:
    return CanonicalRecord(
        source_url="https://example.invalid/post/1",
        raw_capture={
            "payload": {"html": "synthetic raw payload"},
            "content_type": "application/json",
        },
        content={"text": "synthetic post text", "language": "en"},
    )


def test_no_object_store_is_constructed_even_with_full_allas_configuration(tmp_path, monkeypatch):
    sink = build_sink(tmp_path, monkeypatch)

    assert sink.settings.ai26_text_only is True
    assert sink.objects is None


def test_the_run_reports_the_store_as_disabled_rather_than_naming_a_bucket(tmp_path, monkeypatch):
    report = build_sink(tmp_path, monkeypatch).smoke_check()

    assert report["object_store"] == "disabled"
    assert not report["s3_bucket"]


def test_text_persists_without_allas_and_no_pending_marker_is_written(tmp_path, monkeypatch):
    sink = build_sink(tmp_path, monkeypatch)

    stored = sink.ingest(text_record().model_dump(mode="json"))

    # The record is in the (fake) canonical store, with its text intact.
    assert [r.source_url for r in sink.records.records] == ["https://example.invalid/post/1"]
    assert stored.content.text == "synthetic post text"
    # Nothing was deferred, so nothing may claim to be waiting for an object.
    assert sink.pending_raw_uploads == 0
    assert all("raw_capture_pending" not in (event.metadata or {}) for event in stored.provenance)
    # The raw payload stays with the record: MongoDB is the canonical evidence for text-only AI26.
    assert stored.raw_capture.payload == {"html": "synthetic raw payload"}
    # The collected event is still published, so analysis is not blocked by the missing object.
    assert sink.redis is not None
    assert sink.redis.events[0][0] == "collected"
    assert "synthetic raw payload" not in json.dumps(sink.redis.events[0][1])


def test_a_direct_replay_call_is_refused_for_text_only_ai26():
    class Records:
        def __init__(self) -> None:
            self.writes = 0

        def count_documents(self, query: dict) -> int:
            return 3034

        def find(self, query: dict):  # pragma: no cover - must not be reached
            raise AssertionError("a refused replay must not read the pending documents")

        def update_one(self, *args: object, **kwargs: object) -> None:  # pragma: no cover
            self.writes += 1

    class NoUploads:
        def put_bytes(
            self, *args: object, **kwargs: object
        ) -> str:  # pragma: no cover - must not be reached
            raise AssertionError("a text-only replay must not upload")

    records = Records()
    counts = raw_replay.replay_pending(records, NoUploads(), project_id="ai26", text_only=True)

    assert counts["blocked_text_only"] == 3034
    assert counts["replayed"] == 0
    assert records.writes == 0
