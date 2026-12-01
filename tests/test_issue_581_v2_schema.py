"""Synthetic tests for the frozen v2 contract."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "collection" / "tiktok"))

from schema import FIELDS, source_record, validate  # noqa: E402


def test_universal_contract():
    for kind in ("web", "tiktok", "offline"):
        row = source_record("urn:example:" + kind, kind, "pilot", ["AI26", "FI27"],
                            source_json={"extra": {"arbitrary": 1}})
        assert set(row) == FIELDS
        assert len(row) == 16
        assert row["source_downloaded"] is True
        assert row["source_processing"] is False
        with pytest.raises(ValueError):
            validate(dict(row, unexpected=True))


def test_pending_media_cannot_be_transferred():
    row = source_record("https://example.invalid/video", "tiktok", "pilot", ["AI26"],
                        source_file="https://example.invalid/media", source_downloaded=False)
    with pytest.raises(ValueError):
        validate(dict(row, source_processing=True))
    validate(dict(row, source_downloaded=True, source_allas="private:test/video"))
