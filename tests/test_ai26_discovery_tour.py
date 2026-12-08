import unittest

from laclaugpt_data_collection.discovery_tour import discovery_match, discovery_rows


class DiscoveryTourTests(unittest.TestCase):
    def test_public_search_urls(self):
        rows = discovery_rows(
            [
                {"platform": "x", "query": "tekoäly & työ", "region": "FI"},
                {"platform": "tiktok", "query": "AI safety", "region": "GLOBAL_AI"},
                {
                    "platform": "instagram",
                    "query": "#eduskuntavaalit2027",
                    "region": "FI",
                },
            ],
            ["x", "tiktok", "instagram"],
        )
        self.assertIn("teko%C3%A4ly%20%26%20ty%C3%B6", rows[0]["url"])
        self.assertTrue(rows[2]["url"].endswith("/eduskuntavaalit2027/"))
        self.assertEqual(discovery_match(rows, "x", rows[0]["url"]), rows[0])
        self.assertIsNone(discovery_match(rows, "x", "https://x.com/example"))
        self.assertIsNone(
            discovery_match(rows, "x", "https://example.com/search?q=tekoäly")
        )

    def test_invalid_instagram_query(self):
        with self.assertRaises(ValueError):
            discovery_rows(
                [{"platform": "instagram", "query": "two words", "region": "FI"}],
                ["instagram"],
            )
