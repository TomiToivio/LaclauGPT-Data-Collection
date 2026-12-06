"""The v2 collector's promises, tested (#581).

What is asserted here is the part that is expensive to get wrong:

* the sixteen-field contract is closed — an extra root field is a failure, not a warning;
* a re-discovery of the same post does not reset state, duplicate a record, or lose a project label;
* ``source_downloaded`` cannot become true without a verified Allas reference, and a failed upload
  leaves the record recoverable;
* the analysis handoff is safe to re-run after a crash between the copy and the flag.

Fixtures are invented. No corpus content, no real handles beyond the public test targets, no
credentials.
"""

from __future__ import annotations

from pathlib import Path

import mongomock
import pytest

from collection.tiktok import database, download, handoff, schema, scraper
from collection.tiktok.config import ConfigError, load


def record(**overrides):
    base = schema.build(
        source_url="https://www.tiktok.com/@distilled_ai/video/7300000000000000001",
        source_type="tiktok",
        source_reason="AI26 multimodal pilot",
        source_project=["AI26"],
        source_text="tekoäly ja työ",
        source_author="distilled_ai",
    )
    base.update(overrides)
    return base


class TestSchemaContract:
    def test_the_contract_has_exactly_the_sixteen_agreed_fields(self):
        assert schema.FIELDS == (
            "source_url",
            "source_id",
            "source_text",
            "source_type",
            "source_title",
            "source_author",
            "source_published",
            "source_json",
            "source_file",
            "source_downloaded",
            "source_allas",
            "source_insert",
            "source_update",
            "source_project",
            "source_reason",
            "source_processing",
        )

    def test_a_new_record_is_valid_and_claims_nothing_about_media(self):
        built = record()

        assert schema.validate(built) == built
        assert built["source_downloaded"] is True  # no media to archive
        assert built["source_allas"] is None
        assert built["source_processing"] is False

    def test_an_extra_root_field_is_refused_and_named(self):
        with pytest.raises(schema.SchemaViolation, match="unexpected root field"):
            schema.validate({**record(), "source_likes": 12})

    def test_a_missing_field_is_refused_and_named(self):
        broken = record()
        broken.pop("source_reason")

        with pytest.raises(schema.SchemaViolation, match="missing required field"):
            schema.validate(broken)

    def test_booleans_must_be_booleans(self):
        with pytest.raises(schema.SchemaViolation, match="must be a bool"):
            schema.validate({**record(), "source_processing": "false"})

    def test_timestamps_must_carry_a_utc_offset(self):
        with pytest.raises(schema.SchemaViolation, match="must carry a UTC offset"):
            schema.validate({**record(), "source_insert": "2026-12-01T10:00:00"})

    def test_platform_metadata_belongs_in_source_json(self):
        with pytest.raises(schema.SchemaViolation):
            schema.validate({**record(), "source_json": "not-a-document"})

    def test_downloaded_true_for_media_requires_a_verified_reference(self):
        with pytest.raises(schema.SchemaViolation, match="requires a verified source_allas"):
            schema.validate(
                record(
                    source_file="https://example.invalid/v.mp4",
                    source_downloaded=True,
                    source_allas=None,
                )
            )

    def test_a_media_reference_without_media_is_refused(self):
        with pytest.raises(schema.SchemaViolation, match="no media"):
            schema.validate(record(source_file=None, source_allas="s3://bucket/key"))


class TestUpsert:
    @pytest.fixture
    def collection(self):
        db = mongomock.MongoClient().db
        coll = db[database.SOURCE_COLLECTION]
        database.ensure_indexes(coll)
        return coll

    def test_the_identity_index_is_unique(self, collection):
        info = collection.index_information()

        assert info["source_url_unique"]["unique"] is True
        assert {"media_pending", "handoff_pending"} <= set(info)

    def test_a_second_discovery_updates_content_and_keeps_state(self, collection):
        first = record()
        database.upsert(collection, first)
        coll_id = collection.find_one({"source_url": first["source_url"]})

        stored = {**first, "source_text": "edited caption", "source_project": ["FI27"]}
        action = database.upsert(collection, stored)

        assert action == "updated"
        doc = collection.find_one({"source_url": first["source_url"]})
        assert doc["source_text"] == "edited caption"
        assert sorted(doc["source_project"]) == ["AI26", "FI27"]
        assert doc["source_insert"] == coll_id["source_insert"]
        assert doc["source_downloaded"] == coll_id["source_downloaded"]

    def test_a_rediscovery_cannot_reset_the_handoff_flag(self, collection):
        rec = record()
        database.upsert(collection, rec)
        database.mark_processing(collection, rec["source_url"], now=schema.utc_now())

        database.upsert(collection, {**rec, "source_processing": False})

        assert collection.find_one({"source_url": rec["source_url"]})["source_processing"] is True

    def test_downloaded_needs_a_reference(self, collection):
        rec = record(source_file="https://example.invalid/v.mp4", source_downloaded=False)
        database.upsert(collection, rec)

        with pytest.raises(ValueError):
            database.mark_downloaded(
                collection, rec["source_url"], allas_uri="", now=schema.utc_now()
            )

    def test_marking_downloaded_records_reference_and_time(self, collection):
        rec = record(source_file="https://example.invalid/v.mp4", source_downloaded=False)
        database.upsert(collection, rec)
        stamp = schema.utc_now()

        database.mark_downloaded(collection, rec["source_url"], allas_uri="s3://b/k.mp4", now=stamp)

        doc = collection.find_one({"source_url": rec["source_url"]})
        assert doc["source_downloaded"] is True
        assert doc["source_allas"] == "s3://b/k.mp4"
        assert doc["source_update"] == stamp


class FakeFetcher:
    def __init__(self, payload: bytes) -> None:
        self.payload = payload

    def fetch(self, url: str) -> bytes:
        return self.payload


class FakeUploader:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.stored: dict[str, bytes] = {}

    def put(self, key: str, payload: bytes, *, content_type: str = "video/mp4") -> str:
        if self.fail:
            raise download.UploadError("bucket refused the object")
        self.stored[key] = payload
        return f"s3://test-bucket/{key}"


MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 1024


class TestMedia:
    def test_an_html_error_page_is_not_a_download(self):
        assert download.looks_playable(b"<html><body>403 Forbidden</body></html>" * 20) is False

    def test_a_playable_container_is_accepted(self):
        assert download.looks_playable(MP4) is True

    def test_the_stored_key_is_content_addressed(self):
        first = download.media_key("tiktok", "1", "ab" * 32)
        second = download.media_key("tiktok", "2", "ab" * 32)

        assert first == second
        assert first.startswith("tiktok/ab/ab")

    def test_a_successful_archive_returns_a_verified_reference(self, tmp_path):
        uploader = FakeUploader()

        result = download.download_and_archive(
            source_url="u",
            source_id="1",
            source_type="tiktok",
            media_url="https://example.invalid/v.mp4",
            fetcher=FakeFetcher(MP4),
            uploader=uploader,
            staging_dir=tmp_path,
        )

        assert result.error == ""
        assert result.allas_uri.startswith("s3://test-bucket/tiktok/")
        assert result.bytes == len(MP4)
        assert list(uploader.stored) and list(tmp_path.iterdir())

    def test_a_failed_upload_reports_and_offers_no_reference(self):
        result = download.download_and_archive(
            source_url="u",
            source_id="1",
            source_type="tiktok",
            media_url="https://example.invalid/v.mp4",
            fetcher=FakeFetcher(MP4),
            uploader=FakeUploader(fail=True),
        )

        assert result.error.startswith("UploadError")
        assert result.allas_uri == ""

    def test_unplayable_bytes_never_reach_the_uploader(self):
        uploader = FakeUploader()

        result = download.download_and_archive(
            source_url="u",
            source_id="1",
            source_type="tiktok",
            media_url="https://example.invalid/v.mp4",
            fetcher=FakeFetcher(b"<html>nope</html>"),
            uploader=uploader,
        )

        assert result.error.startswith("DownloadError")
        assert uploader.stored == {}


class TestHandoff:
    def test_a_record_is_copied_then_flagged(self):
        client = mongomock.MongoClient()
        source = client.db[database.SOURCE_COLLECTION]
        analysis = client.db[database.ANALYSIS_COLLECTION]
        rec = record()
        database.upsert(source, rec)

        counts = handoff.copy_to_analysis(source, analysis)

        assert counts["copied"] == 1 and counts["pending"] == 0
        assert (
            analysis.find_one({"source_url": rec["source_url"]})["source_text"]
            == rec["source_text"]
        )
        assert source.find_one({"source_url": rec["source_url"]})["source_processing"] is True

    def test_a_crash_between_copy_and_flag_is_safe_to_repeat(self):
        client = mongomock.MongoClient()
        source = client.db[database.SOURCE_COLLECTION]
        analysis = client.db[database.ANALYSIS_COLLECTION]
        rec = record()
        database.upsert(source, rec)
        # Simulate the crash: the copy happened, the flag did not.
        analysis.insert_one({**rec})

        counts = handoff.copy_to_analysis(source, analysis)

        assert counts["copied"] == 1
        assert analysis.count_documents({"source_url": rec["source_url"]}) == 1

    def test_an_archived_but_unflagged_record_is_the_only_work(self):
        client = mongomock.MongoClient()
        source = client.db[database.SOURCE_COLLECTION]
        database.upsert(source, record(source_url="https://www.tiktok.com/@a/video/1"))
        database.upsert(
            source,
            record(
                source_url="https://www.tiktok.com/@a/video/2",
                source_file="https://example.invalid/v.mp4",
                source_downloaded=False,
            ),
        )

        pending = database.pending_handoff(source)

        assert [doc["source_url"] for doc in pending] == ["https://www.tiktok.com/@a/video/1"]


class TestScraperMapping:
    def item(self, **overrides):
        base = {
            "id": "7300000000000000001",
            "desc": "tekoäly ja työ",
            "createTime": "1764500000",
            "author": {"uniqueId": "distilled_ai", "nickname": "Distilled", "verified": False},
            "video": {
                "duration": 30,
                "width": 1080,
                "height": 1920,
                "downloadAddr": "https://cdn.invalid/v.mp4",
            },
            "stats": {"playCount": 10, "diggCount": 1, "commentCount": 2, "shareCount": 3},
            "challenges": [{"hashtagName": "tekoäly"}],
            "music": {"title": "track"},
        }
        base.update(overrides)
        return base

    def test_an_item_becomes_a_valid_record_with_platform_data_in_source_json(self):
        rec = scraper.record_from_item(
            self.item(), project="AI26", reason="pilot", discovery="surface"
        )

        assert schema.validate(rec) == rec
        assert rec["source_url"] == "https://www.tiktok.com/@distilled_ai/video/7300000000000000001"
        assert rec["source_published"].startswith("2025-11-30")
        assert rec["source_file"] == "https://cdn.invalid/v.mp4"
        assert rec["source_downloaded"] is False
        assert rec["source_json"]["metrics"]["play_count"] == 10
        assert rec["source_json"]["hashtags"] == ["tekoäly"]

    def test_a_missing_publication_time_stays_null(self):
        rec = scraper.record_from_item(
            self.item(createTime=None), project="AI26", reason="p", discovery="s"
        )

        assert rec["source_published"] is None

    def test_the_pilot_cap_bounds_one_surface(self):
        payload = {
            "__DEFAULT_SCOPE__": {
                "webapp.user-detail": {
                    "userInfo": {
                        "itemList": [
                            {"itemStruct": self.item(id=str(7300000000000000000 + index))}
                            for index in range(10)
                        ]
                    }
                }
            }
        }

        records = scraper.records_from_capture(
            payload,
            surface_url="https://www.tiktok.com/@distilled_ai",
            project="AI26",
            reason="p",
            limit=3,
        )

        assert len(records) == 3


class TestConfig:
    def test_the_shipped_settings_file_loads(self):
        settings = load(Path(__file__).resolve().parents[1] / "collection/tiktok/tiktok.toml")

        assert settings.database == "laclaugpt"
        assert settings.collection == "laclaugpt_data_collection"
        assert settings.max_videos == 50
        assert "distilled_ai" in settings.accounts

    def test_a_configuration_with_no_targets_is_refused(self, tmp_path):
        path = tmp_path / "empty.toml"
        path.write_text('[tiktok]\naccounts = []\n[database]\nname = "x"\ncollection = "y"\n')

        with pytest.raises(ConfigError, match="at least one account"):
            load(path)

    def test_the_video_cap_is_bounded(self, tmp_path):
        path = tmp_path / "big.toml"
        path.write_text(
            '[collection]\nmax_videos = 5000\n[tiktok]\naccounts = ["a"]\n[database]\nname = "x"\ncollection = "y"\n'
        )

        with pytest.raises(ConfigError, match="between 1 and 500"):
            load(path)


class TestHandoffTarget:
    def test_the_analysis_target_is_a_collection_in_the_same_database(self):
        """#581 says one database with three collections; a second database needs privileges we do not have."""
        settings = load(Path(__file__).resolve().parents[1] / "collection/tiktok/tiktok.toml")

        assert settings.analysis_collection == "laclaugpt_data_analysis"
        assert not hasattr(settings, "analysis_database"), (
            "a second database name invites the wrong handoff"
        )

    def test_the_handoff_writes_beside_the_source_collection(self, tmp_path):
        from collection.tiktok import handoff as handoff_module

        client = mongomock.MongoClient()
        db = client.laclaugpt
        source = db["laclaugpt_data_collection"]
        analysis = db["laclaugpt_data_analysis"]
        database.upsert(source, record())

        counts = handoff_module.copy_to_analysis(source, analysis)

        assert counts["copied"] == 1
        assert analysis.count_documents({}) == 1
        assert "laclaugpt_data_analysis" in db.list_collection_names()
