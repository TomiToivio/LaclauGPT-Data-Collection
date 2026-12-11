"""#705: browser-captured records must carry an explicit language decision.

The measured defect was not a wrong language. It was silence: 1 106 of 1 120 unlabeled records in a 24 h
window carried neither ``language_status`` nor ``language_reason``, and they were concentrated on the two
platforms whose records are written by the browser capture path (tiktok 750/750, instagram 356/356).

``stamp_language_status`` documented the contract but read ``record.source`` as an attribute, while the
capture path stores ``model_dump(mode="json")`` dicts. So the function was correct, called by the server
runners, and a silent no-op everywhere else — the worst combination, because the absence looked like
"nothing to say" rather than "nobody asked".

These tests pin both halves: the stamp works on the dict form, and the capture server calls it before it
writes.
"""

from __future__ import annotations

import inspect

from laclaugpt_data_collection.capture_server import Handler
from laclaugpt_data_collection.language import stamp_language_status


def _browser_record(platform: str, language: str = "", metadata: dict | None = None) -> dict:
    """A record shaped like the browser capture's ``model_dump(mode="json")``."""
    return {
        "platform": platform,
        "source": {
            "platform": platform,
            "language": language,
            "raw_metadata": dict(metadata or {}),
        },
        "provenance": [
            {"stage": "browser_capture", "metadata": {"language_method": "unreported"}},
        ],
    }


def test_a_tiktok_record_without_a_tag_still_says_so() -> None:
    record = _browser_record("tiktok_video")

    stamp_language_status(record)

    raw = record["source"]["raw_metadata"]
    assert raw["language_status"] == "undetermined"
    assert raw["language_reason"], "an undetermined status needs a reason or it is just a second silence"
    assert raw["language_provenance"] == "abstained"
    assert record["source"]["language"] == "", "the stamp must not invent a language"


def test_an_instagram_record_with_a_platform_tag_is_determined() -> None:
    record = _browser_record(
        "instagram",
        language="fi",
        metadata={"language_method": "source_metadata"},
    )

    stamp_language_status(record)

    raw = record["source"]["raw_metadata"]
    assert raw["language_status"] == "determined"
    assert raw["language_reason"] == "source_metadata"
    assert raw["language_provenance"] == "platform_or_feed_metadata"


def test_a_manifest_row_declaration_is_attributable_as_such() -> None:
    record = _browser_record("tiktok_profile", language="fi")
    record["provenance"][-1]["metadata"] = {
        "language_method": "source_metadata",
        "language_declared_by": "manifest_row",
    }

    stamp_language_status(record)

    assert record["source"]["raw_metadata"]["language_provenance"] == "manifest_row"


def test_the_stamp_is_idempotent() -> None:
    record = _browser_record("instagram")

    stamp_language_status(record)
    once = dict(record["source"]["raw_metadata"])
    stamp_language_status(record)

    assert record["source"]["raw_metadata"] == once


def test_a_record_with_no_source_is_left_alone() -> None:
    record: dict = {"platform": "tiktok_video"}
    stamp_language_status(record)
    assert "source" not in record


def test_the_capture_server_stamps_before_it_stores() -> None:
    """A static guard, because the regression was a missing call and not a wrong value.

    Every store call in the capture path must be preceded by the stamp; otherwise a record arrives at the
    sink with no language decision and the stratum is unauditable again.
    """
    source = inspect.getsource(Handler.do_POST)
    for statement in ("stamp_language_status", "upsert_post"):
        assert statement in source, f"{statement} missing from the capture POST path"

    store_at = source.index("upsert_post")
    stamp_before = source.rfind("stamp_language_status", 0, store_at)
    assert stamp_before != -1, "the capture path stores a record without stamping its language decision"
