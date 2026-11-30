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
        self.assertEqual(entry["analysis_state"], "deferred")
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
