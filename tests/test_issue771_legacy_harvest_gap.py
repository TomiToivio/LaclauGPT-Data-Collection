"""Legacy harvest gap from LaclauGPT-TikTok-Scraper (#771).

The umbrella rule is: harvest *only missing useful behaviour* from pinned historical revisions,
with provenance, and do not rewrite what already has a better equivalent. This file measures the
result of that comparison instead of asserting it, so "harvest complete" cannot be claimed while
part of the legacy behaviour is silently dropped.

Measured against `TomiToivio/LaclauGPT-TikTok-Scraper` at `356c3b1` (last commit before the archive
notice). The legacy extension forwarded three TikTok response types that are not post lists:
`/api/comment/list/`, `/api/user/detail/` and `/api/challenge/detail/`. It stored them through its
own Node endpoints (`/tiktok/comment`, `/tiktok/author`, `/tiktok/hashtag`).

The current collector forwards those same responses — `browser/firefox/capture.js` says so in its
header — but the parser returns nothing for them, because every extraction path is post-oriented.
So the request is captured and the content is discarded: the worst of both states, since the
capture costs the researcher's attention and yields no usable record.

These tests pin the current behaviour. They are deliberately written to FAIL when someone
implements the side channel, so that change is made consciously and the expectations move with it.

Synthetic payloads only. No corpus data, no network, no credentials.
"""

from __future__ import annotations

import pytest

from laclaugpt_data_collection.collectors.platforms import tiktok

COMMENT_URL = "https://www.tiktok.com/api/comment/list/?aweme_id=7000000000000000000"
USER_URL = "https://www.tiktok.com/api/user/detail/?uniqueId=synthetic_user"
CHALLENGE_URL = "https://www.tiktok.com/api/challenge/detail/?challengeName=synthetic_tag"


def comment_payload():
    return {
        "comments": [
            {
                "cid": "7000000000000000001",
                "text": "A synthetic comment.",
                "create_time": 1735689600,
                "user": {"unique_id": "synthetic_user", "nickname": "Synthetic"},
                "digg_count": 3,
            }
        ],
        "total": 1,
        "has_more": 0,
    }


def user_payload():
    return {
        "userInfo": {
            "user": {
                "uniqueId": "synthetic_user",
                "nickname": "Synthetic",
                "signature": "A synthetic bio.",
                "verified": False,
            },
            "stats": {"followerCount": 10, "videoCount": 2},
        }
    }


def challenge_payload():
    return {
        "challengeInfo": {
            "challenge": {"id": "9000000000000000000", "title": "synthetic_tag", "desc": ""},
            "stats": {"videoCount": 3, "viewCount": 5},
        }
    }


def post_payload():
    """The post shape the parser does understand, as the control case."""
    return {
        "itemList": [
            {
                "id": "7000000000000000002",
                "desc": "A synthetic post.",
                "createTime": 1735689600,
                "author": {"uniqueId": "synthetic_user", "nickname": "Synthetic"},
                "stats": {"playCount": 7},
            }
        ]
    }


@pytest.mark.parametrize(
    ("name", "url", "payload"),
    [
        ("comment list", COMMENT_URL, comment_payload),
        ("user detail", USER_URL, user_payload),
        ("challenge detail", CHALLENGE_URL, challenge_payload),
    ],
)
def test_a_legacy_non_post_endpoint_currently_yields_no_record(name, url, payload):
    """The gap, measured.

    When this fails, the side channel exists and this test must be replaced by real assertions on
    the parsed comment/account/challenge metadata -- not deleted.
    """
    assert tiktok.capture(payload(), url, url) == [], (
        f"{name} now produces records: implement the assertions for its entity shape "
        "and update docs/harvest/TIKTOK_SCRAPER_2026-12.md"
    )


def test_the_post_path_still_parses_so_the_gap_is_scoped():
    """Only the non-post endpoints are affected; post capture is not broken."""
    posts = tiktok.capture(post_payload(), "https://www.tiktok.com/api/post/item_list/", "https://www.tiktok.com/@synthetic_user")
    assert len(posts) == 1
    # The parser returns the platform item, not a normalised canonical record: the shape here is
    # the legacy item dict, and normalisation happens later in the collector.
    assert posts[0]["id"] == "7000000000000000002"
    assert posts[0]["author"]["uniqueId"] == "synthetic_user"


def test_a_comment_payload_is_not_mistaken_for_a_post():
    """A comment carries a `user` and text like a post does; it must not be promoted to one.

    Promoting comments to posts would inflate the corpus with records that are not publications
    and would make a comment count indistinguishable from a post count.
    """
    posts = tiktok.capture(comment_payload(), COMMENT_URL, COMMENT_URL)
    assert all(p.get("source_url") != COMMENT_URL for p in posts)
    assert posts == []
