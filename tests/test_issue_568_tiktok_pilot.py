"""Pilot targets must be verified before they are trusted (#568).

The verifier's value is in what it refuses to say: a page that loads with an empty video list is not "an account
with no videos", a client-rendered search page is not a blocked one, and a candidate handle with one follower and
zero videos is not a test target. These tests pin those distinctions and the pilot caps.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "verify_tiktok", REPO / "tools" / "verify_tiktok_pilot_targets.py"
)
assert SPEC and SPEC.loader
verify = importlib.util.module_from_spec(SPEC)
sys.modules["verify_tiktok"] = verify
SPEC.loader.exec_module(verify)

from laclaugpt_data_collection.collectors.platforms.tiktok import _universal_data  # noqa: E402


def item(video_id: str = "7300000000000000001", **extra) -> dict:
    payload = {
        "id": video_id,
        "desc": "tekoäly ja työ",
        "createTime": "1700000000",
        "author": {"uniqueId": "distilled_ai", "id": "1", "nickname": "Distilled"},
        "video": {"duration": 30, "width": 1080, "height": 1920},
        "stats": {"playCount": 10, "diggCount": 1},
    }
    payload.update(extra)
    return payload


def html_with_scope(scope: dict) -> str:
    payload = json.dumps({"__DEFAULT_SCOPE__": scope})
    return f'<html><script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">{payload}</script></html>'


class TestProfileScope:
    def test_a_profile_page_embeds_its_videos_under_user_detail(self):
        """The first parser read only `updated-items` and `video-detail`, so a profile yielded nothing."""
        scope = {"webapp.user-detail": {"userInfo": {"itemList": [item("111"), item("222")]}}}

        posts = _universal_data({"__DEFAULT_SCOPE__": scope})

        assert [post["id"] for post in posts] == ["111", "222"]

    def test_an_empty_profile_list_does_not_become_an_error(self):
        scope = {"webapp.user-detail": {"userInfo": {"itemList": []}}}

        assert _universal_data({"__DEFAULT_SCOPE__": scope}) == []


class TestAccountSummary:
    def test_the_account_is_read_from_the_page_without_inference(self):
        scope = {
            "webapp.user-detail": {
                "statusCode": 0,
                "userInfo": {
                    "user": {"uniqueId": "mauton1", "verified": False, "privateAccount": False},
                    "stats": {"followerCount": 196700, "videoCount": 533},
                },
            }
        }

        summary = verify.account_summary(scope)

        assert summary["handle"] == "mauton1"
        assert summary["followers"] == 196700
        assert summary["videos"] == 533

    def test_a_page_without_account_detail_yields_nothing(self):
        assert verify.account_summary({"webapp.app-context": {}}) == {}


class TestExclusions:
    def test_a_livestream_is_excluded_and_counted(self):
        videos, live, image = verify.split_items([item("1"), item("2", liveRoomInfo={"id": "x"})])

        assert [video["id"] for video in videos] == ["1"]
        assert live == 1 and image == 0

    def test_an_image_post_is_excluded_and_counted(self):
        videos, live, image = verify.split_items([item("1", imagePostInfo={"images": [{"x": 1}]})])

        assert videos == []
        assert image == 1 and live == 0


class TestCaps:
    @staticmethod
    def result(label: str, unique: int) -> verify.TargetResult:
        return verify.TargetResult(
            label=label,
            kind="profile",
            url=f"https://example.invalid/{label}",
            required=True,
            language="fi",
            provenance="test",
            status="ok",
            unique_videos=unique,
        )

    def test_the_per_surface_cap_bounds_one_surface(self):
        kept, summary = verify.apply_caps([self.result("a", 18)], per_surface_cap=10, total_cap=50)

        assert kept[0].unique_videos == 10
        assert summary["trimmed"] == 8

    def test_the_total_cap_bounds_the_whole_sample(self):
        kept, summary = verify.apply_caps(
            [self.result("a", 10), self.result("b", 10), self.result("c", 10)],
            per_surface_cap=10,
            total_cap=15,
        )

        assert [row.unique_videos for row in kept] == [10, 5, 0]
        assert summary["kept_total"] == 15
        assert summary["trimmed"] == 15

    def test_caps_never_go_negative(self):
        kept, summary = verify.apply_caps([self.result("a", 3)], per_surface_cap=0, total_cap=0)

        assert kept[0].unique_videos == 0
        assert summary["kept_total"] == 0


class TestStatusVocabulary:
    def test_a_public_profile_with_a_client_side_list_is_not_called_empty(self, monkeypatch):
        class Response:
            status_code = 200
            text = html_with_scope(
                {
                    "webapp.user-detail": {
                        "userInfo": {"itemList": [], "user": {"uniqueId": "x"}, "stats": {}}
                    }
                }
            )

        class Client:
            def get(self, url: str) -> Response:
                return Response()

        result = verify.verify_target({"kind": "profile", "handle": "x"}, client=Client())

        assert result.status == "account_public_items_client_side"
        assert result.account["handle"] == "x"

    def test_a_page_with_no_scopes_at_all_is_reported_as_no_items(self):
        class Response:
            status_code = 200
            text = "<html><body>nothing embedded</body></html>"

        class Client:
            def get(self, url: str) -> Response:
                return Response()

        assert (
            verify.verify_target(
                {"kind": "tag", "url": "https://www.tiktok.com/tag/x"}, client=Client()
            ).status
            == "no_items"
        )

    def test_an_http_error_is_blocked_not_empty(self):
        class Response:
            status_code = 403
            text = ""

        class Client:
            def get(self, url: str) -> Response:
                return Response()

        assert (
            verify.verify_target({"kind": "profile", "handle": "x"}, client=Client()).status
            == "blocked"
        )


class TestRegistry:
    def test_the_shipped_registry_loads_with_caps_and_required_targets(self):
        registry = verify.load_registry(REPO / "configs" / "ai26_tiktok_pilot_targets.toml")

        assert registry["pilot"]["name"] == "ai26_tiktok_multimodal_test"
        assert registry["pilot"]["per_surface_cap"] == 10
        assert registry["pilot"]["total_cap"] == 50
        required = [entry for entry in registry["targets"] if entry.get("required")]
        assert len(required) >= 6

    def test_a_handle_target_becomes_a_profile_url(self):
        assert (
            verify.target_url({"kind": "profile", "handle": "@distilled_ai"})
            == "https://www.tiktok.com/@distilled_ai"
        )
