"""AI26 is text-only until multimodality is authorised (#491).

The directive: no media binaries, no Allas raw objects, no object-store credentials or quota in the path.
The failure it removes is silent — with an object store configured, a quota refusal is written onto every
record as `provenance.metadata.raw_capture_pending`, so the corpus looks like it is accumulating recoverable
evidence gaps that nothing will resolve.

These tests assert the behaviour, with the object store replaced by one that fails loudly if it is touched:
a test that only asserted "no exception" would pass on the very bug the directive is about.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from laclaugpt_data_collection import distributed_capture, raw_replay
from laclaugpt_data_collection.distributed_capture import DistributedCaptureSink
from laclaugpt_data_collection.text_only import TEXT_ONLY_ENV, text_only


class _cursor:
    """The one cursor method replay uses, so a fake does not fail for the wrong reason."""

    def __init__(self, items: Any) -> None:
        self._items = items

    def limit(self, _count: int) -> "_cursor":
        return self

    def __iter__(self):
        return iter(self._items)


class _Forbidden:
    """An object store that fails the test if anything constructs or calls it."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        raise AssertionError("an object store must not be constructed under text-only")


class _ForbiddenStore:
    """A store that fails if it is *used*: the point is that text-only never uploads through it."""

    def put_bytes(self, *args: Any, **kwargs: Any) -> str:
        raise AssertionError("an upload must not happen under text-only")


def _settings(**overrides: Any) -> SimpleNamespace:
    import tempfile

    private_dir = tempfile.mkdtemp(prefix="ai26-private-")
    base = dict(
        project_id="ai26",
        run_id="run-1",
        distributed_requested=True,
        object_backend="s3",  # deliberately still configured: text-only must ignore it
        s3_bucket="allas-bucket",
        s3_prefix_root="projects",
        s3_region="",
        s3_addressing_style="auto",
        s3_signature_version="s3v4",
        effective_s3_endpoint="https://a3s.fi",
        effective_s3_access_key="key",
        effective_s3_secret_key="secret",
        mongodb_uri="mongodb://example.invalid",
        mongodb_database="db",
        redis_url="",
        messaging_backend="none",
        cache_backend="memory",
        distributed_config_backend="file",
        task_queue_backend="memory",
        browser="firefox-local",
        browser_host="127.0.0.1",
        record_backend="mongodb",
        private_config_dir=__import__("pathlib").Path(private_dir),
        machine="laptop",
        execution="cron",
        distributed_namespace=SimpleNamespace(mongo_collection=lambda name: f"ai26__{name}"),
    )
    base.update(overrides)
    settings = SimpleNamespace(**base)
    settings.model_copy = lambda update: SimpleNamespace(**{**base, **update})
    return settings


class TestPolicy:
    def test_ai26_is_text_only_by_default(self):
        assert text_only(project_id="ai26", environ={}) is True

    def test_another_project_is_not_affected(self):
        assert text_only(project_id="ep24", environ={}) is False

    def test_an_explicit_override_can_restore_the_object_store_for_a_future_authorisation(self):
        assert text_only(project_id="ai26", environ={TEXT_ONLY_ENV: "0"}) is False
        assert text_only(project_id="ai26", environ={TEXT_ONLY_ENV: "1"}) is True


class TestSinkConstruction:
    def test_no_object_store_is_constructed_and_no_allas_client_opens(self, monkeypatch):
        monkeypatch.setattr(distributed_capture, "S3ObjectStore", _Forbidden)
        monkeypatch.setattr(distributed_capture, "MongoRecordStore", lambda *a, **k: object())
        monkeypatch.setattr(distributed_capture, "RedisCoordinator", lambda *a, **k: None)
        monkeypatch.delenv(TEXT_ONLY_ENV, raising=False)

        sink = DistributedCaptureSink(_settings())

        assert sink.text_only is True
        assert sink.objects is None

    def test_missing_allas_credentials_do_not_block_a_text_only_ai26_run(self, monkeypatch):
        monkeypatch.setattr(distributed_capture, "S3ObjectStore", _Forbidden)
        monkeypatch.setattr(distributed_capture, "MongoRecordStore", lambda *a, **k: object())
        monkeypatch.setattr(distributed_capture, "RedisCoordinator", lambda *a, **k: None)
        monkeypatch.delenv(TEXT_ONLY_ENV, raising=False)

        # No bucket and no credentials at all: previously this was an invalid distributed configuration.
        sink = DistributedCaptureSink(
            _settings(s3_bucket="", effective_s3_access_key="", effective_s3_secret_key="")
        )

        assert sink.objects is None

    def test_the_smoke_check_names_text_only_instead_of_a_bucket(self, monkeypatch):
        monkeypatch.setattr(distributed_capture, "S3ObjectStore", _Forbidden)
        monkeypatch.setattr(distributed_capture, "MongoRecordStore", lambda *a, **k: object())
        monkeypatch.setattr(distributed_capture, "RedisCoordinator", lambda *a, **k: None)
        monkeypatch.delenv(TEXT_ONLY_ENV, raising=False)

        report = DistributedCaptureSink(_settings()).smoke_check()

        assert report["text_only"] == "true"
        assert report["object_store"].startswith("disabled")
        assert "s3_bucket" not in report

    def test_the_override_restores_the_object_store_path(self, monkeypatch):
        opened: list[str] = []

        class _RecordingStore:
            def __init__(self, **kwargs: Any) -> None:
                opened.append(kwargs["bucket"])

        monkeypatch.setattr(distributed_capture, "S3ObjectStore", _RecordingStore)
        monkeypatch.setattr(distributed_capture, "MongoRecordStore", lambda *a, **k: object())
        monkeypatch.setattr(distributed_capture, "RedisCoordinator", lambda *a, **k: None)
        monkeypatch.setenv(TEXT_ONLY_ENV, "0")

        sink = DistributedCaptureSink(_settings())

        assert sink.text_only is False
        assert opened == ["allas-bucket"]


class TestRawReplay:
    def test_text_only_replay_uploads_nothing_and_writes_no_new_marker(self):
        class _Records:
            def __init__(self) -> None:
                self.writes = 0

            def count_documents(self, query):
                return 3034

            def find(self, query):
                raise AssertionError("text-only replay must not even read the pending documents")

            def update_one(self, *args, **kwargs):
                self.writes += 1

        records = _Records()
        counts = raw_replay.replay_pending(records, _ForbiddenStore(), upload_disabled=True)

        assert counts["skipped_text_only"] == 3034
        assert counts["replayed"] == 0
        assert records.writes == 0

    def test_the_default_is_unchanged_for_other_projects(self):
        class _Records:
            def count_documents(self, query):
                return 0

            def find(self, query):
                return _cursor(())

            def update_one(self, *args, **kwargs):
                raise AssertionError("nothing to update")

        counts = raw_replay.replay_pending(_Records(), objects=None)

        assert counts["skipped_text_only"] == 0
