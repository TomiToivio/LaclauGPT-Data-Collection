import unittest
from types import SimpleNamespace

from laclaugpt_data_collection.collectors.telegram import (
    TelegramCollector,
    collect_public_channel,
)


class TelegramTest(unittest.TestCase):
    def test_only_public_broadcast_original_text(self):
        class Client:
            def get_entity(self, name):
                return SimpleNamespace(broadcast=True, username=name)

            def get_messages(self, entity, limit):
                base = {
                    "post": True, "raw_text": "test statement", "id": 1, "date": "2026-12-08"
                }
                return [
                    SimpleNamespace(**base),
                    SimpleNamespace(**(base | {"fwd_from": True})),
                    SimpleNamespace(**(base | {"post": False})),
                ]

        result = collect_public_channel(
            TelegramCollector("https://t.me/example", client=Client())
        )
        self.assertEqual(len(result.records), 1)
        self.assertEqual(result.records[0].source_url, "https://t.me/example/1")
        self.assertFalse(result.records[0].content.media_references)
        with self.assertRaises(ValueError):
            collect_public_channel(
                TelegramCollector("https://t.me/+private", client=Client())
            )
