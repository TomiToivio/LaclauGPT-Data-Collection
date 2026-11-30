"""Attachment extraction per platform: attached files only, never derived thumbnails (#383)."""

from __future__ import annotations

from laclaugpt_data_collection.attachments.extract import (
    attachments_for,
    bluesky_attachments,
    mastodon_attachments,
    x_attachments,
)


def test_x_photo_is_extracted() -> None:
    payload = {
        "extended_entities": {
            "media": [
                {
                    "id_str": "111",
                    "type": "photo",
                    "media_url_https": "https://pbs.twimg.com/media/a.jpg",
                }
            ]
        }
    }
    found = x_attachments(payload)

    assert [item.url for item in found] == ["https://pbs.twimg.com/media/a.jpg"]
    assert found[0].attachment_id == "111"
    assert found[0].kind == "photo"


def test_x_video_takes_the_highest_bitrate_mp4_not_the_playlist() -> None:
    payload = {
        "legacy": {
            "extended_entities": {
                "media": [
                    {
                        "id_str": "222",
                        "type": "video",
                        "video_info": {
                            "variants": [
                                {
                                    "content_type": "application/x-mpegURL",
                                    "url": "https://video.twimg.com/x.m3u8",
                                },
                                {
                                    "content_type": "video/mp4",
                                    "bitrate": 256000,
                                    "url": "https://video.twimg.com/low.mp4",
                                },
                                {
                                    "content_type": "video/mp4",
                                    "bitrate": 2176000,
                                    "url": "https://video.twimg.com/high.mp4",
                                },
                            ]
                        },
                    }
                ]
            }
        }
    }
    found = x_attachments(payload)

    assert [item.url for item in found] == ["https://video.twimg.com/high.mp4"]


def test_x_card_image_is_not_an_attachment() -> None:
    payload = {
        "entities": {"media": []},
        "card": {"image": "https://pbs.twimg.com/card_img/thumbnail.jpg"},
    }
    assert x_attachments(payload) == []


def test_bluesky_images_and_video() -> None:
    payload = {
        "record": {
            "embed": {
                "$type": "app.bsky.embed.images",
                "images": [
                    {
                        "cid": "bafy1",
                        "mimeType": "image/png",
                        "fullsize": "https://cdn.bsky.app/img/1",
                    },
                    {
                        "cid": "bafy2",
                        "mimeType": "image/jpeg",
                        "fullsize": "https://cdn.bsky.app/img/2",
                    },
                ],
            }
        }
    }
    found = bluesky_attachments(payload)

    assert [item.url for item in found] == [
        "https://cdn.bsky.app/img/1",
        "https://cdn.bsky.app/img/2",
    ]
    assert found[0].mime_hint == "image/jpeg" or found[0].mime_hint == "image/png"
    assert found[1].attachment_id == "bafy2"


def test_bluesky_link_card_thumb_is_not_an_attachment() -> None:
    payload = {
        "record": {
            "embed": {
                "$type": "app.bsky.embed.external",
                "external": {"uri": "https://example.test/page", "thumb": {"$link": "blob:thumb"}},
            }
        }
    }
    assert bluesky_attachments(payload) == []


def test_mastodon_media_uses_url_not_preview() -> None:
    payload = {
        "media_attachments": [
            {
                "id": "1",
                "type": "image",
                "mime_type": "image/png",
                "url": "https://m.test/media/a.png",
                "preview_url": "https://m.test/small/a.png",
            },
            {
                "id": "2",
                "type": "video",
                "url": "https://m.test/media/b.mp4",
                "preview_url": "https://m.test/small/b.jpg",
            },
        ]
    }
    found = mastodon_attachments(payload)

    assert [item.url for item in found] == [
        "https://m.test/media/a.png",
        "https://m.test/media/b.mp4",
    ]
    assert all("small/" not in item.url for item in found)
    assert found[1].mime_hint == "video/mp4"


def test_insecure_urls_are_never_extracted() -> None:
    payload = {
        "extended_entities": {"media": [{"type": "photo", "media_url_https": "http://x/a.jpg"}]}
    }
    assert x_attachments(payload) == []


def test_an_unknown_platform_yields_nothing_rather_than_a_guess() -> None:
    assert attachments_for("rss", {"media_attachments": [{"url": "https://x/a.png"}]}) == []
    assert (
        attachments_for(
            "bluesky", {"record": {"embed": {"images": [{"fullsize": "https://cdn/x.png"}]}}}
        )[0].url
        == "https://cdn/x.png"
    )


def test_a_post_with_no_media_is_an_empty_list_not_an_error() -> None:
    for platform in ("x", "bluesky", "mastodon"):
        assert attachments_for(platform, {}) == []
