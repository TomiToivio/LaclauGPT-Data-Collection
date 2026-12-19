"""Synthetic regressions for Tomi Toivio's CC0 Firefox/background.js at 43a90a6."""

import json

from laclaugpt_data_collection.collectors.platforms import tiktok

PAGE = "https://www.tiktok.com/@fixture"
SEARCH = "https://www.tiktok.com/api/search/general/full/?offset=0"


def test_general_search_filters_before_deduplication():
    video = {"id": "42", "desc": "synthetic post"}
    rows = [
        {"type": 2, "item": {"id": "42", "desc": "other card"}},
        {"type": True, "item": {"id": "invalid"}},
        {"type": 1, "item": video},
        {"type": 1, "itemStruct": dict(video)},
        {"itemStruct": {"id": "43"}},
        {"type": 1, "item": {"id": "44", "liveRoomInfo": {"id": "room"}}},
    ]
    posts = tiktok.capture(json.dumps({"data": rows}), PAGE, SEARCH)
    assert posts == [video, {"id": "43"}]
    assert tiktok.map_item(posts[0], {"source_platform_url": PAGE})["id"] == "42"


def test_other_search_and_playlist_shapes_retain_native_posts():
    post = {"id": "45"}
    data = {"data": [{"type": 2, "itemStruct": post}]}
    assert tiktok.capture(data, PAGE, "api/search/video/?q=search/general/full") == [post]
    playlist = {"itemList": [{"item": post}, post]}
    assert tiktok.capture(playlist, PAGE, "api/user/playlist") == [post]


def test_non_object_responses_are_not_posts():
    for body in ("null", "[]", "false", '<script id="SIGI_STATE">[]</script>'):
        assert tiktok.capture(body, PAGE, SEARCH) == []
