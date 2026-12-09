"""TikTok and Instagram attachments (#651). Synthetic payloads, shaped like the platforms' own objects."""

from __future__ import annotations

from laclaugpt_data_collection.attachments import (
    attachments_for,
    instagram_attachments,
    tiktok_attachments,
)

TIKTOK_VIDEO = {
    "id": "7300000000000000000",
    "desc": "Hallitus leikkaa",
    "video": {
        "playAddr": "https://v16-webapp-prime.tiktok.com/video/tos/alisg/play.mp4",
        "downloadAddr": "https://v16-webapp-prime.tiktok.com/video/tos/alisg/download.mp4",
        "cover": "https://p16-common-sign.tiktokcdn-eu.com/cover.jpg",
        "dynamicCover": "https://p16-common-sign.tiktokcdn-eu.com/dynamic.webp",
        "duration": 27,
    },
}

TIKTOK_PHOTOS = {
    "id": "7300000000000000001",
    "imagePost": {
        "images": [
            {"imageURL": {"urlList": ["https://p16-sign.tiktokcdn.com/a.jpg"]}},
            {"imageURL": {"urlList": ["https://p16-sign.tiktokcdn.com/b.jpg"]}},
        ]
    },
}

INSTAGRAM_REEL = {
    "pk": "3355000000000000000",
    "code": "Dgn9KoBMyQz",
    "video_versions": [{"url": "https://scontent.cdninstagram.com/v/reel.mp4", "width": 720}],
    "image_versions2": {
        "candidates": [
            {"url": "https://scontent.cdninstagram.com/thumb.jpg", "width": 640, "height": 1136}
        ]
    },
}

INSTAGRAM_CAROUSEL = {
    "pk": "3355000000000000001",
    "carousel_media": [
        {
            "pk": "a",
            "image_versions2": {
                "candidates": [
                    {"url": "https://x.cdninstagram.com/1.jpg", "width": 1080, "height": 1080},
                    {"url": "https://x.cdninstagram.com/1s.jpg", "width": 320, "height": 320},
                ]
            },
        },
        {"pk": "b", "video_versions": [{"url": "https://x.cdninstagram.com/2.mp4"}]},
    ],
}


def test_tiktok_video_prefers_the_playable_file():
    refs = tiktok_attachments(TIKTOK_VIDEO)
    assert len(refs) == 1
    assert refs[0].url.endswith("play.mp4")
    assert refs[0].mime_hint == "video/mp4"
    assert refs[0].kind == "video"


def test_tiktok_cover_is_not_an_attachment():
    urls = [ref.url for ref in tiktok_attachments(TIKTOK_VIDEO)]
    assert not any("cover" in url for url in urls)


def test_tiktok_photo_post_keeps_every_image():
    refs = tiktok_attachments(TIKTOK_PHOTOS)
    assert [ref.url.rsplit("/", 1)[-1] for ref in refs] == ["a.jpg", "b.jpg"]
    assert all(ref.kind == "image" for ref in refs)


def test_instagram_reel_takes_the_video_not_the_thumbnail():
    refs = instagram_attachments(INSTAGRAM_REEL)
    assert [ref.mime_hint for ref in refs] == ["video/mp4"]
    assert refs[0].url.endswith("reel.mp4")


def test_instagram_carousel_keeps_children_in_order_and_largest_image():
    refs = instagram_attachments(INSTAGRAM_CAROUSEL)
    assert [ref.url.rsplit("/", 1)[-1] for ref in refs] == ["1.jpg", "2.mp4"]
    assert refs[0].attachment_id.endswith(":0")


def test_instagram_partial_item_yields_nothing():
    partial = {"pk": "1", "code": "abc", "_laclaugpt_partial": True, "caption": {"text": "x"}}
    assert instagram_attachments(partial) == []


def test_dispatch_by_platform():
    assert attachments_for("tiktok", TIKTOK_VIDEO)[0].kind == "video"
    assert attachments_for("instagram", INSTAGRAM_REEL)[0].kind == "video"
    assert attachments_for("threads", TIKTOK_VIDEO) == []
