"""Legacy harvest contract from LaclauGPT-TikTok-Scraper (#771).

The umbrella rule is: harvest *only missing useful behaviour* from pinned historical revisions,
with provenance, and do not rewrite what already has a better equivalent. This file pins the
result of that comparison so a future refactor cannot quietly drop a salvaged record family.

Measured against `TomiToivio/LaclauGPT-TikTok-Scraper` at `356c3b1`. The legacy extension forwarded
three TikTok response types that are not post lists -- `/api/comment/list/`, `/api/user/detail/`
and `/api/challenge/detail/` -- and stored them through its own Node endpoints. They are harvested
here by `collectors/platforms/tiktok_extras.py`, registered in `AUX_PARSERS` under distinct
platform-kind values so their dedup keys cannot collide with posts'.

An earlier draft of this file asserted the opposite -- that the payloads were captured and
discarded. That was wrong: it probed `tiktok.capture`, which is the post parser, and the auxiliary
families live in their own module by design. The tests below assert the correct contract.

Synthetic payloads only. No corpus data, no network, no credentials.
"""

from __future__ import annotations

import pytest

from laclaugpt_data_collection.collectors.platforms import (
    AUX_PARSERS,
    PARSERS,
    tiktok,
    tiktok_extras,
)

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
    ("name", "kind", "url", "payload"),
    [
        ("comment list", "tiktok_comment", COMMENT_URL, comment_payload),
        ("user detail", "tiktok_user", USER_URL, user_payload),
        ("challenge detail", "tiktok_challenge", CHALLENGE_URL, challenge_payload),
    ],
)
def test_each_legacy_record_family_is_harvested_under_its_own_kind(name, kind, url, payload):
    assert kind in AUX_PARSERS, f"{name} has no auxiliary parser registered"
    assert AUX_PARSERS[kind] is tiktok_extras
    assert tiktok_extras.capture(payload(), url, url), f"{name} produced no record"


def test_auxiliary_kinds_never_collide_with_post_kinds():
    """A comment must not share a dedup namespace with a post, or counts inflate."""
    for kind in ("tiktok_comment", "tiktok_user", "tiktok_challenge"):
        assert kind not in PARSERS
    assert "tiktok" in PARSERS and PARSERS["tiktok"] is tiktok


def test_the_post_path_still_parses():
    """Only the non-post endpoints are affected; post capture is not broken."""
    posts = tiktok.capture(
        post_payload(),
        "https://www.tiktok.com/api/post/item_list/",
        "https://www.tiktok.com/@synthetic_user",
    )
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
    assert tiktok.capture(comment_payload(), COMMENT_URL, COMMENT_URL) == []
    # ...while the auxiliary parser does return it, under its own kind.
    assert tiktok_extras.capture(comment_payload(), COMMENT_URL, COMMENT_URL)
