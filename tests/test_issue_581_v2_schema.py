"""Synthetic tests for the frozen v2 contract."""

import pytest

from collection.tiktok.schema import FIELDS, build, validate


def test_universal_contract():
    for kind in ("web", "tiktok", "offline"):
        row = build(
            source_url="urn:example:" + kind,
            source_type=kind,
            source_reason="pilot",
            source_project=["AI26", "FI27"],
            source_json={"extra": {"arbitrary": 1}},
        )
        assert set(row) == set(FIELDS)
        assert len(row) == 16
        assert row["source_downloaded"] is True
        assert row["source_processing"] is False
        with pytest.raises(ValueError):
            validate(dict(row, unexpected=True))


def test_pending_media_cannot_be_transferred():
    row = build(
        source_url="https://example.invalid/video",
        source_type="tiktok",
        source_reason="pilot",
        source_project=["AI26"],
        source_file="https://example.invalid/media",
    )
    with pytest.raises(ValueError):
        validate(dict(row, source_processing=True))
    validate(dict(row, source_downloaded=True, source_allas="private:test/video"))


def test_persisted_contract_and_handoff():
    import mongomock

    from collection.tiktok import database, handoff

    db = mongomock.MongoClient().pilot
    source = db[database.SOURCE_COLLECTION]
    analysis = db[database.ANALYSIS_COLLECTION]
    row = build(
        source_url="https://example.invalid/video",
        source_type="tiktok",
        source_reason="pilot",
        source_project=["AI26"],
        source_file="https://example.invalid/media?token=private",
    )
    database.upsert(source, row)
    validate(source.find_one({}, {"_id": 0}))
    database.mark_downloaded(
        source, row["source_url"], allas_uri="s3://private/video", now=row["source_update"]
    )
    handoff.copy_to_analysis(source, analysis)
    transferred = analysis.find_one({}, {"_id": 0})
    assert transferred["source_file"] == "s3://private/video"
    analysis.update_one({}, {"$set": {"analysis_result": "keep"}})
    source.update_one({}, {"$set": {"source_processing": False}})
    handoff.copy_to_analysis(source, analysis)
    assert analysis.find_one()["analysis_result"] == "keep"


def test_allas_verifies_actual_object_bytes():
    from io import BytesIO

    from collection.tiktok.download import AllasUploader, UploadError

    class S3:
        def put_object(self, **kwargs):
            self.payload = kwargs["Body"]

        def get_object(self, **kwargs):
            return {"Body": BytesIO(self.payload + b"corrupt")}

    uploader = AllasUploader(client=S3(), bucket="private-test")
    with pytest.raises(UploadError):
        uploader.put("video.mp4", b"video")
