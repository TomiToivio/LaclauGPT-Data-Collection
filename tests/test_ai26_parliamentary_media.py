"""Scoped media regression checks for issue #651."""
import unittest

from laclaugpt_data_collection.config import Settings
from laclaugpt_data_collection.distributed_media_runner import parliamentary_record


class ParliamentaryMediaTests(unittest.TestCase):
    def test_default_text_only(self):
        settings = Settings(_env_file=None, project_id="ai26",
                            ai26_tiktok_pilot=False, ai26_parliamentary_media=False)
        self.assertTrue(settings.ai26_text_only)

    def test_reject_default_collection(self):
        settings = Settings(_env_file=None, project_id="ai26",
                            ai26_tiktok_pilot=False, ai26_parliamentary_media=True,
                            ai26_collection_id="ai26")
        with self.assertRaises(ValueError):
            settings.validate_parliamentary_media()

    def test_author_and_arena_required(self):
        roster = {(platform, "example") for platform in ("x", "instagram", "tiktok")}
        for platform in ("x", "instagram", "tiktok"):
            record = {"source": {"platform": platform, "author": "@Example",
                                  "raw_metadata": {"arena": "parliamentary"}}}
            self.assertTrue(parliamentary_record(record, roster))
            record["source"]["author"] = "stranger"
            self.assertFalse(parliamentary_record(record, roster))
            record["source"]["author"] = "example"
            record["source"]["raw_metadata"]["arena"] = "elites"
            self.assertFalse(parliamentary_record(record, roster))
