import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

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
