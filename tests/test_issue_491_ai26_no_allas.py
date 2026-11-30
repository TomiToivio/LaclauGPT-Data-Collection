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
