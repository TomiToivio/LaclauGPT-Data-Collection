"""Captured TikTok bytes must be attributable to the record of the page they played on (#178).

The #656 fix made the add-on send the file at all. The live run then showed the second half of
the problem: TikTok signs its play address per page render, and the CDN answers from a *different*
path than the page state holds, so the captured URL matches no media reference and the record kept
`object_ref: ""` while 16,781,305 verified bytes sat in the store under

    …/video/tos/no1a/tos-no1a-ve-0068-no/osIzlQQI0PCQscmSAwiiwbBCCaAIOFAEIjfMyW/…
    record:  …/video/tos/useast2a/tos-useast2a-ve-68c811-euttp/o8gsgBIGRDnCwexLIBMZMAgMILYlepzAijRHeL/…

The page the request came from is the stable key. These tests pin the rule and the two places it
is unsafe: a profile feed (many videos under one document URL) and a page with two records.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from laclaugpt_data_collection.media import CaptureTimeMediaHandoff
from laclaugpt_data_collection.store import CollectionStore

VIDEO_PAGE = "https://www.tiktok.com/@minjakoskela/video/7553326117294198038"
FEED_PAGE = "https://www.tiktok.com/@minjakoskela"
SIGNED_URL = (
    "https://v16-webapp-prime.tiktok.com/video/tos/useast2a/"
    "tos-useast2a-ve-68c811-euttp/o8gsgBIGRDnCwexLIBMZMAgMILYlepzAijRHeL/"
    "?mime_type=video_mp4&expire=1796918312"
)
CDN_URL = (
    "https://v16-webapp-prime.tiktok.com/video/tos/no1a/tos-no1a-ve-0068-no/"
    "osIzlQQI0PCQscmSAwiiwbBCCaAIOFAEIjfMyW/?mime_type=video_mp4&expire=1796918312"
)
PAYLOAD = b"\x00\x00\x00\x18ftypmp42" + b"\xab" * 4096


@pytest.fixture()
def store(tmp_path: Path) -> CollectionStore:
    return CollectionStore(tmp_path / "data")


def _record(store: CollectionStore, *, page: str = VIDEO_PAGE, collection: str = "ai26_tiktok_multimodal_test") -> dict:
    record = {
        "collection_id": collection,
        "source": {"platform": "tiktok", "url": page},
        "source_url": page,
        "content": {
            "media_references": [
                {"kind": "video", "media_index": 0, "url": SIGNED_URL},
                {"kind": "thumbnail", "media_index": 1, "url": SIGNED_URL + "&thumb=1"},
            ]
        },
    }
    return record


def test_bytes_from_a_cdn_url_link_through_the_video_page(store: CollectionStore):
    handoff = CaptureTimeMediaHandoff(store)
    handoff.register_record(_record(store))

    result = handoff.capture(CDN_URL, PAYLOAD, "video/mp4", VIDEO_PAGE)

    assert result["linked"] == 1
    assert result["status"] == "completed"
    assert result["byte_size"] == len(PAYLOAD)
    # The verified object is recorded against the reference the record actually carries.
    states = store.media_states(VIDEO_PAGE, collection_id="ai26_tiktok_multimodal_test")
    assert states and states[0]["status"] == "completed"
    assert states[0]["byte_size"] == len(PAYLOAD)
    assert states[0]["sha256"] == result["sha256"]


def test_a_feed_page_is_never_used_to_guess_which_video_the_bytes_belong_to(store: CollectionStore):
    handoff = CaptureTimeMediaHandoff(store)
    handoff.register_record(_record(store, page=FEED_PAGE))

    result = handoff.capture(CDN_URL, PAYLOAD, "video/mp4", FEED_PAGE)

    assert result["linked"] == 0
    assert result["status"] == "pending_link"


def test_two_records_on_one_page_leave_the_bytes_unlinked(store: CollectionStore):
    # A single-video page normally holds one record; if two are registered against it the
    # attribution is ambiguous, and ambiguity must lose to an empty link, not to a guess.
    store.register_media_reference(SIGNED_URL, "ai26:tiktok:aaaaaaaaaaaaaaaa:0", "tiktok", VIDEO_PAGE, 0)
    store.register_media_reference(
        SIGNED_URL + "&other=1", "ai26:tiktok:bbbbbbbbbbbbbbbb:0", "tiktok", VIDEO_PAGE, 0
    )
    handoff = CaptureTimeMediaHandoff(store)

    result = handoff.capture(CDN_URL, PAYLOAD, "video/mp4", VIDEO_PAGE)

    assert result["linked"] == 0
    assert result["status"] == "pending_link"


def test_bytes_that_arrive_before_the_record_are_attached_when_it_lands(store: CollectionStore):
    handoff = CaptureTimeMediaHandoff(store)

    early = handoff.capture(CDN_URL, PAYLOAD, "video/mp4", VIDEO_PAGE)
    assert early["linked"] == 0

    record = _record(store)
    reconciled = handoff.register_record(record)

    assert reconciled == 1
    video = record["content"]["media_references"][0]
    assert video["object_ref"] == early["local_path"]
    assert video["checksum"] == early["sha256"]
    assert video["metadata"]["byte_size"] == len(PAYLOAD)
    assert video["metadata"]["download_status"] == "completed"
    # The thumbnail must not be given the video's bytes.
    assert record["content"]["media_references"][1].get("object_ref") in (None, "")


def test_an_exact_url_match_still_wins(store: CollectionStore):
    handoff = CaptureTimeMediaHandoff(store)
    handoff.register_record(_record(store))

    result = handoff.capture(SIGNED_URL, PAYLOAD, "video/mp4", VIDEO_PAGE)

    assert result["linked"] == 1
    assert result["status"] == "completed"
