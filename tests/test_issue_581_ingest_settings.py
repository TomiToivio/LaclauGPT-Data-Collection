"""The media settings are honoured before anything is downloaded or uploaded (#581)."""

from __future__ import annotations

from dataclasses import replace

import mongomock

from collection.tiktok import database, ingest, schema
from collection.tiktok.config import load


def _record(*, source_file: str | None = None) -> dict:
    return schema.build(
        source_url="https://www.tiktok.com/@distilled_ai/video/7300000000000000001",
        source_type="tiktok",
        source_reason="pilot",
        source_project=["AI26"],
        source_file=source_file,
    )


class _Fetcher:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def fetch(self, url: str) -> bytes:
        self.calls.append(url)
        return b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 1024


class _Uploader:
    def put(self, key: str, payload: bytes, *, content_type: str = "video/mp4") -> str:
        return f"s3://test/{key}"


def _run(monkeypatch, tmp_path, *, record, settings, fetcher=None, uploader=None):
    collection = mongomock.MongoClient().db[database.SOURCE_COLLECTION]
    database.ensure_indexes(collection)
    monkeypatch.setattr(ingest.scraper, "records_from_capture", lambda *a, **k: [record])
    return collection, ingest.ingest(
        {},
        settings=settings,
        collection=collection,
        surface="https://www.tiktok.com/@distilled_ai",
        fetcher=fetcher or _Fetcher(),
        uploader=uploader,
    )


def test_no_media_record_does_not_require_allas_credentials(monkeypatch, tmp_path):
    settings = replace(load(), upload_to_allas=False)

    def no_allas(*args, **kwargs):
        raise AssertionError("AllasUploader must not be constructed without media")

    monkeypatch.setattr(ingest.download, "AllasUploader", no_allas)
    collection, result = _run(monkeypatch, tmp_path, record=_record(), settings=settings)

    assert result["inserted"] == 1
    assert result["failed"] == 0
    assert collection.find_one()["source_downloaded"] is True


def test_upload_disabled_leaves_media_pending_with_a_reason(monkeypatch, tmp_path):
    settings = replace(load(), upload_to_allas=False)
    collection, result = _run(
        monkeypatch,
        tmp_path,
        record=_record(source_file="https://cdn.invalid/v.mp4"),
        settings=settings,
        uploader=None,
    )

    stored = collection.find_one()
    assert result["failed"] == 1
    assert result["archived"] == 0
    assert stored["source_downloaded"] is False
    assert "upload disabled" in stored["source_json"]["media"]["last_error"]


def test_download_disabled_stores_the_record_without_fetching(monkeypatch, tmp_path):
    settings = replace(load(), download=False)
    fetcher = _Fetcher()
    collection, result = _run(
        monkeypatch,
        tmp_path,
        record=_record(source_file="https://cdn.invalid/v.mp4"),
        settings=settings,
        fetcher=fetcher,
    )

    assert fetcher.calls == []
    assert result["skipped_media"] == 1
    assert collection.find_one()["source_downloaded"] is False


def test_a_successful_ingest_marks_the_verified_reference(monkeypatch, tmp_path):
    settings = load()
    collection, result = _run(
        monkeypatch,
        tmp_path,
        record=_record(source_file="https://cdn.invalid/v.mp4"),
        settings=settings,
        uploader=_Uploader(),
    )

    stored = collection.find_one()
    assert result["archived"] == 1
    assert result["failed"] == 0
    assert stored["source_downloaded"] is True
    assert stored["source_allas"].startswith("s3://test/tiktok/")
