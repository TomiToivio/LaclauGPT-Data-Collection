import unittest

from laclaugpt_data_collection.collectors.youtube import (
    YouTubeCollector,
    discover_channel_videos,
)


class TranscriptOnlyTest(unittest.TestCase):
    def test_channel_discovery(self):
        def loader(url, limit):
            self.assertTrue(url.endswith("/videos"))
            self.assertEqual(limit, 3)
            return {
                "entries": [{"id": "abcdefghijk"}, {"id": "abcdefghijk"}, {"id": "bad"}]
            }

        self.assertEqual(
            discover_channel_videos(
                "https://www.youtube.com/@example", limit=3, loader=loader
            ),
            ["https://www.youtube.com/watch?v=abcdefghijk"],
        )
        with self.assertRaises(ValueError):
            discover_channel_videos(
                "https://example.com/@example", limit=3, loader=loader
            )

    def test_captions_only_no_media(self):
        info = {
            "id": "abcdefghijk",
            "title": "Synthetic",
            "upload_date": "20261208",
            "description": "not a transcript",
            "formats": [{"url": "https://example.org/video"}],
        }

        def collect(loader):
            return YouTubeCollector(
                ["https://www.youtube.com/watch?v=abcdefghijk"],
                transcript_only=True,
                info_loader=lambda url: info,
                transcript_loader=loader,
            ).collect()

        empty = collect(lambda video_id: ("", "", "no_captions"))
        self.assertFalse(empty.records)
        self.assertTrue(empty.warnings)
        result = collect(lambda video_id: ("published captions", "fixture", ""))
        self.assertEqual(len(result.records), 1)
        record = result.records[0]
        self.assertFalse(record.content.media_references)
        self.assertEqual(record.content.text, "published captions")
