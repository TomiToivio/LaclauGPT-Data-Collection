"""Recovery retries locally staged media and respects the disabled pilot settings (#581)."""

from dataclasses import replace
from unittest.mock import Mock

import pytest

from collection.tiktok import download
from collection.tiktok.config import load
from collection.tiktok.cron import media_recovery

MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 1024


def test_upload_failure_recovers_staged_bytes_without_refetch(tmp_path):
    fetcher = Mock()
    fetcher.fetch.return_value = MP4
    uploader = Mock()
    uploader.put.side_effect = RuntimeError("private endpoint and signed URL")
    kwargs = dict(
        source_url="https://example.invalid/video/1",
        source_id="1",
        source_type="tiktok",
        media_url="https://example.invalid/expiring",
        fetcher=fetcher,
        uploader=uploader,
        staging_dir=tmp_path,
    )
    failed = download.download_and_archive(**kwargs)
    assert failed.error == "UploadError: upload failed (RuntimeError)"
    assert not failed.allas_uri

    fetcher.fetch.side_effect = RuntimeError("expired")
    uploader.put.side_effect = None
    uploader.put.return_value = "s3://test-bucket/video.mp4"
    completed = download.download_and_archive(**kwargs)

    assert completed.allas_uri == "s3://test-bucket/video.mp4"
    assert completed.sha256 == failed.sha256
    assert completed.bytes == len(MP4)
    fetcher.fetch.assert_called_once()
    assert uploader.put.call_args.args[1] == MP4


@pytest.mark.parametrize("flag", ["enabled", "download", "upload_to_allas"])
def test_disabled_recovery_never_constructs_network_clients(monkeypatch, flag):
    settings = replace(load(), enabled=True, download=True, upload_to_allas=True)
    settings = replace(settings, **{flag: False})
    monkeypatch.setattr(media_recovery, "load", lambda: settings)
    database = Mock()
    uploader = Mock()
    monkeypatch.setattr(media_recovery, "open_database", database)
    monkeypatch.setattr(download, "AllasUploader", uploader)

    result = media_recovery.run()
    assert result["skipped"] == "media recovery disabled"
    database.assert_not_called()
    uploader.assert_not_called()
