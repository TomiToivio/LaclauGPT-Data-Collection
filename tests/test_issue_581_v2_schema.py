"""Synthetic tests for the frozen v2 contract."""
import pytest

from collection.tiktok.schema import FIELDS, build, validate


def test_universal_contract():
    for kind in ("web", "tiktok", "offline"):
        row = build(source_url="urn:example:" + kind, source_type=kind, source_reason="pilot", source_project=["AI26", "FI27"],
                            source_json={"extra": {"arbitrary": 1}})
        assert set(row) == set(FIELDS)
        assert len(row) == 16
        assert row["source_downloaded"] is True
        assert row["source_processing"] is False
        with pytest.raises(ValueError):
            validate(dict(row, unexpected=True))


def test_pending_media_cannot_be_transferred():
    row = build(source_url="https://example.invalid/video", source_type="tiktok", source_reason="pilot", source_project=["AI26"],
                        source_file="https://example.invalid/media")
    with pytest.raises(ValueError):
        validate(dict(row, source_processing=True))
    validate(dict(row, source_downloaded=True, source_allas="private:test/video"))
