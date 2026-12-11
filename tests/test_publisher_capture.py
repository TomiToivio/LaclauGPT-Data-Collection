import json
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from types import SimpleNamespace
from unittest.mock import Mock, patch

from laclaugpt_data_collection.capture_server import Handler
from laclaugpt_data_collection.publisher_capture import publisher_record, publisher_rows
from laclaugpt_data_collection.store import CollectionStore


class PublisherCaptureTests(unittest.TestCase):
    def test_firefox_article_is_attributed_and_stored_once(self):
        with TemporaryDirectory() as directory:
            tmp_path = Path(directory)
            rows = publisher_rows(Path(__file__).parents[1] / "configs/studies/ai26.sources.example.toml")
            assert set(rows) == {
                "left_european_parliament", "sanders", "open_future", "afl_cio", "ideas_letter",
            }
            row = rows["afl_cio"]
            capture = dict(url="https://aflcio.org/example", text="Public article. " * 20,
                           published_at="2026-11-28", title="Example")
            record = publisher_record(row, capture, "workstation").model_dump(mode="json")
            store = CollectionStore(tmp_path)
            try:
                assert store.upsert_post(record, "")
                assert not store.upsert_post(record, "")
                saved = json.loads((store.normalized_dir / "web.jsonl").read_text())
                assert saved["content"]["text"] == capture["text"].strip()
                assert saved["source"]["raw_metadata"]["arena"] == "grassroots"
                assert saved["source"]["raw_metadata"]["source_name"] == "afl_cio"
                assert saved["source"]["created_at"].startswith("2026-11-28")
            finally:
                store.close()
            with self.assertRaises(ValueError):
                publisher_record(row, dict(capture, url="http://aflcio.org/example"), "workstation")

    def test_ideas_letter_fallback_is_scoped_to_configured_public_origin(self):
        rows = publisher_rows(Path(__file__).parents[1] / "configs/studies/ai26.sources.example.toml")
        row = rows["ideas_letter"]
        capture = dict(url="https://www.theideasletter.org/essay/example/",
                       text="Public essay. " * 20, published_at="2026-11-28", title="Example")
        record = publisher_record(row, capture, "workstation")
        assert record.source.raw_metadata["source_name"] == "ideas_letter"
        assert record.source.raw_metadata["arena"] == "elites"
        for url in ("https://www.theideasletter.org.evil.example/essay/",
                    "http://www.theideasletter.org/essay/"):
            with self.assertRaises(ValueError):
                publisher_record(row, dict(capture, url=url), "workstation")

    def test_publisher_import_failure_returns_error_then_accepts_a_later_capture(self):
        rows = publisher_rows(Path(__file__).parents[1] / "configs/studies/ai26.sources.example.toml")
        upsert = Mock(side_effect=[True, False])
        server = SimpleNamespace(
            active=lambda: True, publishers=rows, lock=Lock(), machine="workstation",
            store=SimpleNamespace(upsert_post=upsert), stats={"posts": 0}, publisher_outcomes={},
        )
        payload = json.dumps({
            "name": "afl_cio", "outcome": "article", "url": "https://aflcio.org/example",
            "text": "Synthetic article. " * 20, "published_at": "2026-11-28",
        }).encode()

        def request():
            reply = Mock()
            Handler.do_POST(SimpleNamespace(
                path="/publisher",
                headers={"Content-Length": str(len(payload)), "X-LaclauGPT-Publisher": "1"},
                rfile=BytesIO(payload), server=server, _json=reply,
            ))
            return reply

        with patch(
            "laclaugpt_data_collection.capture_server.publisher_record",
            side_effect=ImportError("private diagnostic"),
        ):
            request().assert_called_once_with(500, {"error": "capture_failed"})
        upsert.assert_not_called()
        assert server.publisher_outcomes == {}
        assert server.stats["posts"] == 0

        request().assert_called_once_with(200, {"outcome": "stored"})
        request().assert_called_once_with(200, {"outcome": "already_stored"})
        assert server.stats["posts"] == 1
        assert upsert.call_count == 2
