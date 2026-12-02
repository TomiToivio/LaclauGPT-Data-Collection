"""A capture that yielded nothing must say why (#581).

Three payload shapes, three verdicts, and the cost of confusing them is a night: a login-walled shell reads exactly
like an account with no videos unless someone checks `videoCount`, and a page this parser does not know reads like
both unless the scopes are checked first.
"""

from __future__ import annotations

import json

from collection.tiktok import diagnosis


def login_walled_html(*, video_count: int | None = 18) -> str:
    scope = {
        "__DEFAULT_SCOPE__": {
            "webapp.app-context": {"language": "en"},
            "webapp.user-detail": {
                "statusCode": 0,
                "userInfo": {
                    "user": {"uniqueId": "distilled_ai"},
                    "stats": {"videoCount": video_count},
                    "itemList": [],
                },
            },
        }
    }
    return (
        '<html><body><script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">'
        f"{json.dumps(scope)}</script></body></html>"
    )


def content_html() -> str:
    return '<html><body><a href="https://www.tiktok.com/@x/video/7412345678901234567">v</a></body></html>'


def challenge_html() -> str:
    return "<html><body>verify you are human</body></html>"


class TestDiagnosis:
    def test_a_logged_out_profile_is_session_required_not_empty(self):
        """The night's confusion: the account has 18 videos and the page hides all of them."""
        payload = login_walled_html(video_count=18)

        assert diagnosis.diagnose(payload, parsed=0) == "session_required"
        assert diagnosis.video_count(payload) == 18

    def test_an_account_with_no_videos_is_empty_account(self):
        payload = login_walled_html(video_count=0)

        assert diagnosis.diagnose(payload, parsed=0) == "empty_account"

    def test_a_page_with_no_content_scope_is_unrecognised(self):
        assert diagnosis.diagnose(challenge_html(), parsed=0) == "unrecognised"
        assert (
            diagnosis.diagnose({"__DEFAULT_SCOPE__": {"webapp.i18n": {}}}, parsed=0)
            == "unrecognised"
        )

    def test_content_on_the_page_but_no_records_is_a_parser_gap(self):
        """Not a wall and not an empty account: the page had a video link and the parser produced nothing."""
        assert diagnosis.diagnose(content_html(), parsed=0) == "unparsed_content"

    def test_a_successful_capture_has_no_reason(self):
        assert diagnosis.diagnose(content_html(), parsed=3) == ""

    def test_a_json_capture_is_read_the_same_way(self):
        payload = {
            "__DEFAULT_SCOPE__": {
                "webapp.user-detail": {
                    "userInfo": {"stats": {"videoCount": 533}, "itemList": []},
                }
            }
        }

        assert diagnosis.diagnose(payload, parsed=0) == "session_required"
        assert diagnosis.video_count(payload) == 533


class TestIngestReportsIt:
    def test_ingest_summary_carries_the_reason_and_the_account_total(self, tmp_path, monkeypatch):
        """A pilot run that collected nothing must be legible from its own output."""
        from collection.tiktok import ingest as ingest_module
        from collection.tiktok.config import Settings

        class Collector:
            def __init__(self):
                self.documents: list[dict] = []

            def find_one(self, *args, **kwargs):
                return None

            def count_documents(self, *args, **kwargs):
                return len(self.documents)

            def insert_one(self, document):
                self.documents.append(document)

            def update_one(self, *args, **kwargs):
                return None

        settings = Settings(
            dataset="ai26_tiktok_test",
            enabled=True,
            max_videos=10,
            accounts=(),
            searches=(),
            hashtags=(),
            download=False,
            upload_to_allas=False,
            parallel_downloads=1,
            database="laclaugpt",
            collection="laclaugpt_data_collection",
            analysis_collection="laclaugpt_data_analysis",
            project="AI26",
            reason="pilot",
            staging_dir=tmp_path,
        )

        result = ingest_module.ingest(
            login_walled_html(video_count=162),
            settings=settings,
            collection=Collector(),
            surface="https://www.tiktok.com/@tekoalyolli",
            uploader=None,
        )

        assert result["parsed"] == 0
        assert result["reason"] == "session_required"
        assert result["video_count"] == 162
