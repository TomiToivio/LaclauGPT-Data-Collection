import unittest
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import patch

from laclaugpt_data_collection.ai26_attachment_archive import (
    archive_record,
    candidates,
    checked_target,
    media_type,
)

NOW = datetime(2026, 1, 1, tzinfo=UTC)
URL = "https://example.invalid/a.pdf"


class Collection:
    def __init__(self):
        self.writes = []

    def update_one(self, query, update):
        self.writes.append((query, update))
        return SimpleNamespace(matched_count=1)


class Objects:
    def put_bytes(self, key, body, *, content_type, verify):
        assert verify and key.startswith("media/attachments/")
        return "s3://synthetic/" + key


def record():
    return {"_id": "synthetic", "project_id": "ai26",
            "handoff": {"revision": "original"},
            "content": {"text": "Synthetic text", "media_references": [{"url": URL}]},
            "source": {"raw_metadata": {"external_urls": [URL, "https://example.invalid/page"]}}}


class ArchiveTests(unittest.TestCase):
    def test_provenance_and_no_analysis_write(self):
        r = record()
        c = Collection()
        result = archive_record(r, c, Objects(), fetcher=lambda _: (b"%PDF-synthetic", "application/pdf"), now=NOW)
        self.assertEqual(result["archived"], 1)
        query, update = c.writes[0]
        self.assertEqual(query["project_id"], "ai26")
        self.assertEqual(query["handoff.revision"], "original")
        key, entry = next(iter(update["$set"].items()))
        self.assertTrue(key.startswith("source.raw_metadata.ai26_attachment_archive."))
        # One vocabulary for "collected, not processed": a consumer that filters on
        # "not_analysed" must not miss a file the worker stored as "deferred" (#383).
        self.assertEqual(entry["analysis_state"], "not_analysed")
        self.assertEqual(entry["state"], "archived")
        self.assertEqual(r["handoff"], {"revision": "original"})
        self.assertEqual(candidates(r), [URL])

    def test_failed_upload_retries(self):
        class Failing:
            def put_bytes(self, *args, **kwargs):
                raise OSError("private endpoint")
        c = Collection()
        result = archive_record(record(), c, Failing(),
                                fetcher=lambda _: (b"%PDF-synthetic", "application/pdf"), now=NOW)
        self.assertEqual(result["failed"], 1)
        entry = next(iter(c.writes[0][1]["$set"].values()))
        self.assertEqual(entry["error_category"], "OSError")
        self.assertNotIn("object_ref", entry)
        self.assertNotIn("private endpoint", str(entry))

    def test_scope_and_types(self):
        with self.assertRaises(ValueError):
            candidates({**record(), "project_id": "ep24"})
        for body, mime in [(b"\x89PNG\r\n\x1a\n", "image/png"), (b"0000ftyp0000", "video/mp4")]:
            self.assertEqual(media_type(body), mime)
        with self.assertRaises(ValueError):
            media_type(b"<html>not media</html>")
        with patch("socket.getaddrinfo", return_value=[(0, 0, 0, "", ("127.0.0.1", 443))]):
            with self.assertRaises(ValueError):
                checked_target(URL, {"example.invalid"})
        with self.assertRaises(ValueError):
            checked_target(URL, {"other.invalid"})

    def test_recapture_keeps_archive_state(self):
        from laclaugpt_data_collection.storage.remote import _preserve_ai26_raw_history

        old = record()
        old["source"]["raw_metadata"]["ai26_attachment_archive"] = {
            "synthetic-id": {"state": "archived"}
        }
        incoming = record()
        _preserve_ai26_raw_history(incoming, old)
        self.assertEqual(incoming["source"]["raw_metadata"]["ai26_attachment_archive"],
                         {"synthetic-id": {"state": "archived"}})


def test_worker_reads_native_capture_without_modifying_text():
    r = record()
    r["source"]["platform"] = "bluesky"
    r["content"]["media_references"] = []
    r["source"]["raw_metadata"] = {}
    r["raw_capture"] = {"payload": {"post": {
        "record": {"text": "Synthetic"},
        "embed": {"images": [{"fullsize": "https://example.invalid/image.png"}],
                  "external": {"thumb": "https://example.invalid/preview.png",
                               "uri": URL, "mimeType": "application/pdf"}},
    }}}
    assert candidates(r) == ["https://example.invalid/image.png", URL]
    assert r["content"]["text"] == "Synthetic text"


def test_worker_native_x_video_and_mastodon():
    r = record()
    r["source"]["raw_metadata"] = {}
    r["content"]["media_references"] = [
        {"kind": "thumbnail", "url": "https://example.invalid/preview.png"}
    ]
    r["source"]["platform"] = "x"
    r["raw_capture"] = {"payload": {"legacy": {"extended_entities": {"media": [
        {"type": "video", "video_info": {"variants": [
            {"bitrate": 100, "url": "https://example.invalid/low.mp4"},
            {"bitrate": 200, "url": "https://example.invalid/high.mp4"},
        ]}}
    ]}}}}
    assert candidates(r) == ["https://example.invalid/high.mp4"]
    r["source"]["platform"] = "mastodon"
    r["raw_capture"] = {"payload": {"media_attachments": [
        {"type": "image", "url": "https://example.invalid/full.png",
         "preview_url": "https://example.invalid/preview.png"}
    ]}}
    assert candidates(r) == ["https://example.invalid/full.png"]


def test_two_workers_and_expiry():
    import mongomock

    from laclaugpt_data_collection.distributed import ProjectNamespace
    from laclaugpt_data_collection.redis_control import RedisLeaseCoordinator
    from tests.test_redis_control import FakeRedis

    redis = FakeRedis()
    first = RedisLeaseCoordinator(redis, ProjectNamespace("ai26"))
    second = RedisLeaseCoordinator(redis, ProjectNamespace("ai26"))
    c = mongomock.MongoClient().db.records
    r = record()
    c.insert_one(r)
    uploads = []

    class Store(Objects):
        def put_bytes(self, *args, **kwargs):
            uploads.append(args[0])
            return super().put_bytes(*args, **kwargs)

    def competing_fetch(_):
        assert archive_record(r, c, Store(), fetcher=lambda _: None,
                              leases=second, now=NOW)["skipped"] == 1
        return b"%PDF-synthetic", "application/pdf"

    assert archive_record(r, c, Store(), fetcher=competing_fetch,
                          leases=first, now=NOW)["archived"] == 1
    assert archive_record(r, c, Store(), fetcher=lambda _: None,
                          leases=second, now=NOW)["skipped"] == 1
    assert len(uploads) == 1

    c.delete_many({})
    c.insert_one(r)

    def expired_fetch(_):
        redis.values.clear()  # Simulate expiry during the first worker's fetch.
        assert archive_record(r, c, Store(), fetcher=lambda _: (b"%PDF-synthetic", "application/pdf"),
                              leases=second, now=NOW)["archived"] == 1
        return b"%PDF-synthetic", "application/pdf"

    assert archive_record(r, c, Store(), fetcher=expired_fetch,
                          leases=first, now=NOW)["skipped"] == 1
    assert len(uploads) == 2
    assert c.find_one()["source"]["raw_metadata"]["ai26_attachment_archive"]
    assert c.find_one()["handoff"] == r["handoff"]
