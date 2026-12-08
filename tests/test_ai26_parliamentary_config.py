import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from build_ai26_parliamentary_config import build_config


class ParliamentaryConfigTests(unittest.TestCase):
    def setUp(self):
        self.base = {
            "study": "ai26",
            "groups": [{"id": "global"}],
            "window": {"start": "2026-01-01", "end": "2027-12-31"},
        }
        self.row = {
            "actor": "Example",
            "party": "example",
            "platform": "x",
            "handle": "example",
            "verification": "official_link",
        }
        self.inventory = {
            "study": "ai26",
            "arena": "parliamentary",
            "accounts": [self.row],
        }

    def test_scoped_roster(self):
        self.inventory["accounts"] += [
            dict(self.row, platform="instagram"),
            dict(self.row, platform="tiktok"),
            dict(self.row, handle="unknown", verification="pending_role"),
            self.row,
        ]
        output = build_config(self.base, self.inventory)
        self.assertEqual(len(output["groups"]), 1)
        self.assertEqual(
            output["groups"][0]["accounts"],
            {"x": ["example"], "instagram": ["example"], "tiktok": ["example"]},
        )
        self.assertEqual(output["groups"][0]["arena"], "parliamentary")
        self.assertTrue(output["collection_policy"]["drop_unattributed_x"])
        self.assertEqual(self.base["groups"], [{"id": "global"}])

    def test_profile_urls_include_handle(self):
        config = build_config(self.base, self.inventory)
        expected = {
            "x": "https://x.com/example",
            "instagram": "https://www.instagram.com/example/",
            "tiktok": "https://www.tiktok.com/@example",
        }
        for platform, url in expected.items():
            template = config["platforms"][platform]["base_urls"][0]
            self.assertEqual(template.format(handle="example"), url)

    def test_conflict(self):
        self.inventory["accounts"].append(dict(self.row, actor="Other"))
        with self.assertRaises(ValueError):
            build_config(self.base, self.inventory)

    def test_wrong_scope(self):
        self.inventory["arena"] = "elites"
        with self.assertRaises(ValueError):
            build_config(self.base, self.inventory)
