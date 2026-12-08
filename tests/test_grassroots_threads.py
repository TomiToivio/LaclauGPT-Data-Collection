import unittest

from laclaugpt_data_collection.collectors.threads import ThreadsCollector


class ThreadsTest(unittest.TestCase):
    def test_only_organization_posts(self):
        class Response:
            status_code = 200

            def json(self):
                base = {
                    "id": "1",
                    "username": "example",
                    "text": "public statement",
                    "timestamp": "2026-12-08T00:00:00Z",
                    "permalink": "https://www.threads.net/@example/post/ABC",
                }
                return {
                    "data": [
                        base,
                        {**base, "username": "other"},
                        {**base, "is_quote_post": True},
                        {**base, "permalink": "https://example.org/post/ABC"},
                    ]
                }

        def getter(url, **kwargs):
            self.assertEqual(kwargs["headers"]["Authorization"], "Bearer synthetic")
            self.assertNotIn("synthetic", url)
            self.assertFalse(kwargs["allow_redirects"])
            return Response().json()

        result = ThreadsCollector(
            "example", token="synthetic", query="example", getter=getter
        ).collect()
        self.assertEqual(len(result.records), 1)
        self.assertEqual(result.records[0].content.text, "public statement")
        self.assertFalse(result.records[0].content.media_references)

    def test_missing_token(self):
        with self.assertRaises(ValueError):
            ThreadsCollector("example", token="", query="example")
