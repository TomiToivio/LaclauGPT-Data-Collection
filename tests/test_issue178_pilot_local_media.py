"""The TikTok pilot's media-plane guard, and its one explicit local-only exception (#178).

#450 made AI26 text-only; #568 re-authorized multimodal capture but only for a complete
distributed configuration (MongoDB + Allas). #178 needs a localhost smoke test while the Allas
project quota refuses writes (#396), so the guard gains a second, explicitly named switch:
`LACLAUGPT_AI26_TIKTOK_PILOT_LOCAL_MEDIA`. These tests pin that it is never inferred.
"""

from __future__ import annotations

import pytest

from laclaugpt_data_collection.ai26_browser import _browser_settings


@pytest.fixture(autouse=True)
def ai26_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "LACLAUGPT_AI26_TIKTOK_PILOT",
        "LACLAUGPT_AI26_TIKTOK_PILOT_LOCAL_MEDIA",
        "LACLAUGPT_OBJECT_BACKEND",
        "LACLAUGPT_S3_BUCKET",
        "LACLAUGPT_S3_ENDPOINT_URL",
        "LACLAUGPT_RECORD_BACKEND",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LACLAUGPT_PROJECT_ID", "ai26")
    monkeypatch.setenv("LACLAUGPT_MONGODB_URI", "mongodb://example.invalid:27017/db")


def test_without_the_pilot_the_profile_stays_text_only(monkeypatch: pytest.MonkeyPatch):
    # S3 settings alone must not turn multimodal capture on.
    monkeypatch.setenv("LACLAUGPT_OBJECT_BACKEND", "s3")
    monkeypatch.setenv("LACLAUGPT_S3_BUCKET", "bucket")
    monkeypatch.setenv("LACLAUGPT_S3_ENDPOINT_URL", "https://a3s.fi")

    settings = _browser_settings()

    assert settings.capture_media_inline is False
    assert settings.object_backend == "filesystem"


def test_a_filesystem_pilot_still_demands_allas(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LACLAUGPT_AI26_TIKTOK_PILOT", "true")
    monkeypatch.setenv("LACLAUGPT_OBJECT_BACKEND", "filesystem")

    with pytest.raises(ValueError, match="LACLAUGPT_S3_BUCKET"):
        _browser_settings()


def test_the_local_media_flag_admits_a_filesystem_pilot(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LACLAUGPT_AI26_TIKTOK_PILOT", "true")
    monkeypatch.setenv("LACLAUGPT_AI26_TIKTOK_PILOT_LOCAL_MEDIA", "true")
    monkeypatch.setenv("LACLAUGPT_OBJECT_BACKEND", "filesystem")

    settings = _browser_settings()

    assert settings.capture_media_inline is True
    assert settings.object_backend == "filesystem"
    assert settings.ai26_collection_id == "ai26_tiktok_multimodal_test"


def test_the_local_media_flag_does_not_bypass_mongodb(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LACLAUGPT_AI26_TIKTOK_PILOT", "true")
    monkeypatch.setenv("LACLAUGPT_AI26_TIKTOK_PILOT_LOCAL_MEDIA", "true")
    monkeypatch.setenv("LACLAUGPT_OBJECT_BACKEND", "filesystem")
    monkeypatch.delenv("LACLAUGPT_MONGODB_URI")

    with pytest.raises(ValueError, match="LACLAUGPT_MONGODB_URI"):
        _browser_settings()


def test_a_complete_s3_pilot_needs_no_local_flag(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LACLAUGPT_AI26_TIKTOK_PILOT", "true")
    monkeypatch.setenv("LACLAUGPT_OBJECT_BACKEND", "s3")
    monkeypatch.setenv("LACLAUGPT_S3_BUCKET", "LaclauGPT-AI26")
    monkeypatch.setenv("LACLAUGPT_S3_ENDPOINT_URL", "https://a3s.fi")

    settings = _browser_settings()

    assert settings.capture_media_inline is True
    assert settings.object_backend == "s3"


def test_the_local_media_flag_does_not_apply_to_an_s3_pilot(monkeypatch: pytest.MonkeyPatch):
    # A stray local flag must not relax the S3 requirements.
    monkeypatch.setenv("LACLAUGPT_AI26_TIKTOK_PILOT", "true")
    monkeypatch.setenv("LACLAUGPT_AI26_TIKTOK_PILOT_LOCAL_MEDIA", "true")
    monkeypatch.setenv("LACLAUGPT_OBJECT_BACKEND", "s3")

    with pytest.raises(ValueError, match="LACLAUGPT_S3_BUCKET"):
        _browser_settings()
