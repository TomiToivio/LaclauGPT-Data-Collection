"""AI26 TikTok multimodal pilot contract (#568).

Offline only: these tests prove the opt-in profile, immediate capture-time
handoff and distributed media-state behaviour. They do not contact TikTok,
MongoDB or CSC Allas.
"""

from __future__ import annotations

from pathlib import Path

import mongomock

from laclaugpt_data_collection.ai26_browser import _browser_settings
from laclaugpt_data_collection.handoff import build_handoff
from laclaugpt_data_collection.media import CaptureTimeMediaHandoff, MediaBackend
from laclaugpt_data_collection.media_state import MongoMediaStateStore
from laclaugpt_data_collection.storage.remote import MongoRecordStore
from laclaugpt_data_collection.store import CollectionStore

MEDIA_URL = "https://v16-webapp-prime.tiktok.com/video/tos/example"
SOURCE_URL = "https://www.tiktok.com/@synthetic/video/7300000000000000001"
BODY = b"synthetic-public-video-bytes"
PILOT = "ai26_tiktok_multimodal_test"


class RecordingBackend(MediaBackend):
    def __init__(self) -> None:
        self.saved: list[tuple[str, bytes, str]] = []

    def save(self, key: str, data: bytes, mime_type: str) -> str:
        self.saved.append((key, data, mime_type))
        return f"s3://private-bucket/projects/ai26/media/{key}"

    def exists(self, key: str) -> bool:
        del key
        return False


def record() -> dict:
    return {
        "collection_id": PILOT,
        "source_url": SOURCE_URL,
        "source": {"platform": "tiktok"},
        "content": {
            "text": "Synthetic AI video",
            "media_references": [
                {"kind": "video", "url": MEDIA_URL, "media_index": 0},
            ],
        },
    }


def test_pilot_is_explicit_and_keeps_normal_ai26_text_only(monkeypatch) -> None:
    monkeypatch.delenv("LACLAUGPT_AI26_TIKTOK_PILOT", raising=False)
    normal = _browser_settings()
    assert normal.ai26_text_only is True
    assert normal.capture_media_inline is False

    monkeypatch.setenv("LACLAUGPT_AI26_TIKTOK_PILOT", "1")
    monkeypatch.setenv("LACLAUGPT_MONGODB_URI", "mongodb://example.invalid/laclaugpt")
    monkeypatch.setenv("LACLAUGPT_RECORD_BACKEND", "mongodb")
    monkeypatch.setenv("LACLAUGPT_OBJECT_BACKEND", "s3")
    monkeypatch.setenv("LACLAUGPT_S3_BUCKET", "LaclauGPT-AI26")
    monkeypatch.setenv("LACLAUGPT_S3_ENDPOINT_URL", "https://a3s.fi")
    pilot = _browser_settings()
    assert pilot.ai26_text_only is False
    assert pilot.capture_media_inline is True
    assert pilot.ai26_collection_id == PILOT


def test_capture_before_record_links_bytes_before_the_row_is_written(tmp_path: Path) -> None:
    backend = RecordingBackend()
    store = CollectionStore(tmp_path)
    seen = []
    handoff = CaptureTimeMediaHandoff(
        store,
        backend=backend,
        on_captured=lambda job, captured: seen.append((job, captured)),
    )
    value = record()
    assert handoff.register_record(value) == 0

    outcome = handoff.capture(MEDIA_URL, BODY, "video/mp4")

    assert outcome["status"] == "completed"
    assert outcome["linked"] == 1
    assert seen and seen[0][0].collection_id == PILOT
    assert backend.saved and backend.saved[0][1] == BODY

    # A later metadata payload reconciles the already-captured bytes before the
    # canonical row is written.
    assert handoff.register_record(value) == 1
    assert value["content"]["media_references"][0]["object_ref"].startswith("s3://")
    assert value["content"]["media_references"][0]["checksum"] == outcome["sha256"]
    store.close()


def test_pending_media_state_is_not_overwritten_by_a_verified_capture() -> None:
    state = MongoMediaStateStore(
        "",
        "laclaugpt",
        "ai26__media",
        project_id="ai26",
        client=mongomock.MongoClient(),
    )
    state.ensure_pending(
        collection_id=PILOT,
        platform="tiktok",
        source_id=SOURCE_URL,
        media_index=0,
        url=MEDIA_URL,
    )
    assert state.find(PILOT, MEDIA_URL)["status"] == "pending"
    state.record_verified(
        collection_id=PILOT,
        platform="tiktok",
        source_id=SOURCE_URL,
        media_index=0,
        url=MEDIA_URL,
        media_key="key",
        object_ref="s3://private-bucket/video.mp4",
        sha256="a" * 64,
        byte_size=len(BODY),
        mime_type="video/mp4",
    )
    state.ensure_pending(
        collection_id=PILOT,
        platform="tiktok",
        source_id=SOURCE_URL,
        media_index=0,
        url=MEDIA_URL,
    )
    stored = state.find(PILOT, MEDIA_URL)
    assert stored["status"] == "verified"
    assert stored["object_ref"] == "s3://private-bucket/video.mp4"
    assert state.status_counts(PILOT) == {"verified": 1}


def test_repeated_capture_is_idempotent_for_the_media_index(tmp_path: Path) -> None:
    store = CollectionStore(tmp_path)
    handoff = CaptureTimeMediaHandoff(store, backend=RecordingBackend())
    value = record()
    handoff.register_record(value)

    first = handoff.capture(MEDIA_URL, BODY, "video/mp4")
    second = handoff.capture(MEDIA_URL, BODY, "video/mp4")

    assert first["sha256"] == second["sha256"]
    assert len(store.media_references_for_url(MEDIA_URL)) == 1
    assert len(store.media_states(SOURCE_URL, collection_id=PILOT)) == 1
    assert store.media_states(SOURCE_URL, collection_id=PILOT)[0]["status"] == "completed"
    store.close()


def test_pending_media_state_can_record_a_sanitized_failure() -> None:
    state = MongoMediaStateStore(
        "",
        "laclaugpt",
        "ai26__media",
        project_id="ai26",
        client=mongomock.MongoClient(),
    )
    state.ensure_pending(
        collection_id=PILOT,
        platform="tiktok",
        source_id=SOURCE_URL,
        media_index=0,
        url=MEDIA_URL,
    )
    state.record_failed(
        collection_id=PILOT,
        url=MEDIA_URL,
        reason="media_upload_failed",
        attempts=1,
    )
    stored = state.find(PILOT, MEDIA_URL)
    assert stored["status"] == "failed"
    assert stored["failure_reason"] == "media_upload_failed"
    assert stored["attempts"] == 1


def test_extension_media_path_is_scoped_to_tiktok_video_bytes() -> None:
    root = Path(__file__).resolve().parents[1]
    text = (root / "browser" / "firefox" / "capture.js").read_text(encoding="utf-8")
    assert "isTikTokMedia" in text
    # #656: TikTok plays through MSE, so the file arrives as an XHR and its webRequest type is
    # "xmlhttprequest". Pinning "media" here is what made the media path dead code on this platform.
    assert "TIKTOK_MEDIA_TYPES" in text and '"xmlhttprequest"' in text
    assert "TIKTOK_FULL_FILE" in text, "only a whole-file URL may be archived as the video"
    assert "video/" in text
    assert "/media-capture" in text
    assert "inlineMediaMaxBytes" in text
    assert "filter.write(event.data)" in text
    manifest = (root / "browser" / "firefox" / "manifest.json").read_text(encoding="utf-8")
    assert "*://*.tiktokcdn-eu.com/*" in manifest


def test_pilot_handoff_waits_for_verified_video_not_caption_text() -> None:
    value = {
        "collection_id": PILOT,
        "source_url": SOURCE_URL,
        "source": {
            "platform": "tiktok",
            "created_at": "2026-12-01T10:00:00Z",
        },
        "content": {
            "text": "Caption only is not enough for the multimodal pilot",
            "media_references": [
                {"kind": "video", "url": MEDIA_URL, "media_index": 0},
            ],
        },
        "provenance": [{"metadata": {"collection_id": PILOT}}],
    }
    before = build_handoff(value, project_id="ai26")
    assert before["status"] == "waiting_media"

    value["content"]["media_references"][0]["object_ref"] = "s3://private-bucket/video.mp4"
    value["content"]["media_references"][0]["checksum"] = "a" * 64
    after = build_handoff(value, project_id="ai26")
    assert after["status"] == "ready"


def test_sink_merges_verified_state_without_rewriting_pending_refs() -> None:
    from laclaugpt_data_collection.distributed_capture import DistributedCaptureSink
    from laclaugpt_data_collection.models import CanonicalRecord

    state = MongoMediaStateStore(
        "",
        "laclaugpt",
        "ai26__media",
        project_id="ai26",
        client=mongomock.MongoClient(),
    )
    state.record_verified(
        collection_id=PILOT,
        platform="tiktok",
        source_id=SOURCE_URL,
        media_index=0,
        url=MEDIA_URL,
        media_key="key",
        object_ref="s3://private-bucket/video.mp4",
        sha256="b" * 64,
        byte_size=len(BODY),
        mime_type="video/mp4",
    )
    sink = DistributedCaptureSink.__new__(DistributedCaptureSink)
    sink.media_state = state
    canonical = CanonicalRecord.model_validate(
        {
            "source_url": SOURCE_URL,
            "source": {"platform": "tiktok"},
            "content": {
                "text": "Synthetic AI video",
                "media_references": [
                    {"kind": "video", "url": MEDIA_URL, "media_index": 0},
                ],
            },
            "provenance": [{"metadata": {"collection_id": PILOT}}],
        }
    )
    sink._merge_media_state(canonical, PILOT)
    ref = canonical.content.media_references[0]
    assert ref.object_ref == "s3://private-bucket/video.mp4"
    assert ref.checksum == "b" * 64
    assert ref.metadata["download_status"] == "completed"


def test_existing_mongo_row_is_linked_immediately_after_verified_upload() -> None:
    collection = mongomock.MongoClient()["laclaugpt"]["ai26__records"]
    collection.insert_one(
        {
            "project_id": "ai26",
            "collection_id": PILOT,
            "source_url": SOURCE_URL,
            "source": {"platform": "tiktok", "created_at": "2026-12-01T10:00:00Z"},
            "content": {
                "text": "Synthetic AI video",
                "media_references": [
                    {"kind": "video", "url": MEDIA_URL, "media_index": 0},
                ],
            },
            "provenance": [{"metadata": {"collection_id": PILOT}}],
            "handoff": {"run_id": "synthetic-run", "status": "waiting_media"},
        }
    )
    store = MongoRecordStore.__new__(MongoRecordStore)
    store.project_id = "ai26"
    store._collection = collection

    assert store.link_media_reference(
        collection_id=PILOT,
        source_id=SOURCE_URL,
        media_index=0,
        url=MEDIA_URL,
        object_ref="s3://private-bucket/video.mp4",
        sha256="c" * 64,
        byte_size=len(BODY),
        mime_type="video/mp4",
    )
    document = collection.find_one({"source_url": SOURCE_URL})
    ref = document["content"]["media_references"][0]
    assert ref["object_ref"] == "s3://private-bucket/video.mp4"
    assert ref["checksum"] == "c" * 64
    assert document["handoff"]["status"] == "ready"
