from laclaugpt_data_collection.config import Settings
from laclaugpt_data_collection.distributed_media_runner import run_distributed_media
from laclaugpt_data_collection.storage.remote import _preserve_ai26_raw_history


def test_ai26_media_is_noop_even_with_stale_s3_configuration(tmp_path):
    result = run_distributed_media(
        Settings(_env_file=None, project_id="ai26", object_backend="s3"),
        study_config=tmp_path / "nonexistent.yaml",
        data_root=tmp_path / "nonexistent",
    )
    assert result["status"] == "disabled"
    assert result["attempted"] == 0
    assert not (tmp_path / "nonexistent").exists()


def test_raw_history_never_mislabels_a_new_capture():
    pending = {"metadata": {"raw_capture_pending": "quota_exhausted"}}
    old = {"raw_capture": {"ref": "s3://synthetic/old", "checksum": "old"},
           "provenance": [pending]}
    incoming = {"raw_capture": {"checksum": "new", "payload": {"text": "new"}},
                "provenance": [{"metadata": {}}]}
    _preserve_ai26_raw_history(incoming, old)
    assert not incoming["raw_capture"].get("ref")
    assert pending in incoming["provenance"]
    assert incoming["provenance"][-1]["metadata"]["historical_raw_objects"] == [
        {"ref": "s3://synthetic/old", "checksum": "old"}
    ]


def test_same_raw_checksum_keeps_historical_object_ref():
    old = {"raw_capture": {"ref": "s3://synthetic/old", "checksum": "same"}}
    incoming = {"raw_capture": {"checksum": "same"}, "provenance": []}
    _preserve_ai26_raw_history(incoming, old)
    assert incoming["raw_capture"]["ref"] == "s3://synthetic/old"


def test_metadata_only_repair_is_bounded_and_scoped(tmp_path, monkeypatch):
    import runpy
    from pathlib import Path

    calls = []

    class FakeStore:
        def __init__(self, uri, database, collection, project_id):
            calls.append((uri, database, collection, project_id))

        def reconcile_waiting_media(self, *, collection_id, limit):
            calls.append((collection_id, limit))
            return 2

    monkeypatch.setattr("laclaugpt_data_collection.storage.remote.MongoRecordStore", FakeStore)
    script = Path(__file__).resolve().parents[1] / "scripts/reconcile_ai26_text_handoffs.py"
    reconcile = runpy.run_path(str(script))["reconcile"]
    settings = Settings(
        _env_file=None, project_id="ai26", object_backend="s3",
        mongodb_uri="mongodb://example.invalid:27017", mongodb_database="synthetic",
        mongodb_collection="synthetic_records", data_root=tmp_path,
    )
    assert reconcile(settings, limit=17) == 2
    assert calls == [
        ("mongodb://example.invalid:27017", "synthetic", "synthetic_records", "ai26"),
        ("ai26", 17),
    ]
