"""The acquisition method survives the browser paths (#607).

The contract audit found `source.collection_method` empty on essentially every canonical record, so
"how was this obtained" was not recoverable from the corpus. Two browser paths lost it in different
places: the simple `BrowserCapture` envelope carried the method but `capture_to_record` did not pass
it on, and the platform path serialised `normalise(...)` output without an explicit method. The
compatibility constructor then built `SourceSection` with the blank default, so there was nothing
left to notice.

The rule these tests pin: **preserve what the boundary observed, never infer it.** A record whose
collector did not say how it fetched keeps an empty method — an invented method is worse than a
blank one, because a blank can be investigated later and a guess cannot.
"""

from __future__ import annotations

from laclaugpt_data_collection.capture import BrowserCapture
from laclaugpt_data_collection.capture_server import capture_to_record
from laclaugpt_data_collection.models import CanonicalRecord, NormalizedRecord
from laclaugpt_data_collection.normalize import normalise


def _capture(**overrides) -> BrowserCapture:
    payload = {
        "source_url": "https://example.invalid/posts/1",
        "platform": "x",
        "captured_at": "2026-12-14T10:00:00+00:00",
        "post_id": "1",
        "author": "someone",
        "text": "A post about a datacentre.",
    }
    payload.update(overrides)
    return BrowserCapture(**payload)


# ----------------------------------------------------------------------------------------------
# Path 1: the simple BrowserCapture envelope
# ----------------------------------------------------------------------------------------------


def test_envelope_method_reaches_the_record():
    record = capture_to_record(_capture())
    assert record.source.collection_method == "browser-extension"


def test_an_explicitly_different_method_is_preserved_not_normalised():
    record = capture_to_record(_capture(collection_method="firefox"))
    assert record.source.collection_method == "firefox"


def test_the_method_survives_serialisation():
    record = capture_to_record(_capture(collection_method="firefox"))
    payload = record.model_dump(mode="json")
    assert payload["source"]["collection_method"] == "firefox"


def test_the_method_survives_a_full_record_round_trip():
    record = capture_to_record(_capture())
    restored = CanonicalRecord.model_validate_json(record.model_dump_json())
    assert restored.source.collection_method == "browser-extension"


def test_capture_time_and_publication_time_stay_separate_facts():
    record = capture_to_record(_capture())
    assert record.source.collected_at == "2026-12-14T10:00:00+00:00"
    assert record.source.created_at is None, "a capture clock is not a publication date"


# ----------------------------------------------------------------------------------------------
# The compatibility constructor: explicit wins, absent stays unknown
# ----------------------------------------------------------------------------------------------


def test_compatibility_constructor_carries_an_explicit_method():
    record = NormalizedRecord(
        document_id="1",
        platform="x",
        source_url="https://example.invalid/posts/1",
        collection_method="http",
    )
    assert record.source.collection_method == "http"


def test_compatibility_constructor_leaves_an_unknown_method_unknown():
    record = NormalizedRecord(
        document_id="1",
        platform="x",
        source_url="https://example.invalid/posts/1",
    )
    assert record.source.collection_method == ""


# ----------------------------------------------------------------------------------------------
# Path 2: the platform parser path, through normalise()
# ----------------------------------------------------------------------------------------------


def test_normalise_carries_the_method_the_caller_observed():
    record = normalise("x", {"id": "1", "link": "https://example.invalid/1", "body": "text"}, collection_method="browser-extension")
    assert record.source.collection_method == "browser-extension"


def test_normalise_prefers_an_explicit_argument_over_a_mapped_value():
    record = normalise(
        "x",
        {
            "id": "1",
            "link": "https://example.invalid/1",
            "body": "text",
            "collection_method": "mapped-value",
        },
        collection_method="explicit",
    )
    assert record.source.collection_method == "explicit"


def test_normalise_uses_a_mapped_value_when_no_argument_is_given():
    record = normalise(
        "x",
        {
            "id": "1",
            "link": "https://example.invalid/1",
            "body": "text",
            "collection_method": "rss",
        },
    )
    assert record.source.collection_method == "rss"


def test_normalise_does_not_invent_a_method_for_the_platform():
    record = normalise("x", {"id": "1", "link": "https://example.invalid/1", "body": "text"})
    assert record.source.collection_method == "", (
        "an X record is not evidence of how it was fetched"
    )


# ----------------------------------------------------------------------------------------------
# The public export must not carry raw capture metadata (#607, #423)
# ----------------------------------------------------------------------------------------------


def test_raw_capture_is_not_part_of_the_source_method_surface():
    """The method belongs in `source`; the raw payload stays in `raw_capture` and never travels
    with it. This asserts the two did not get merged while fixing the first."""
    record = capture_to_record(_capture())
    payload = record.model_dump(mode="json")
    assert "collection_method" in payload["source"]
    assert "collection_method" not in payload["raw_capture"].get("metadata", {})
    assert payload["raw_capture"]["payload"], "the exact received item is still preserved"


# ----------------------------------------------------------------------------------------------
# Storage and read-back: the method is still there after the filesystem store
# ----------------------------------------------------------------------------------------------


def test_the_method_survives_storage_and_read_back(tmp_path):
    """The store is the last boundary before the corpus.

    `upsert_post` writes the normalized JSONL the collection audit reads, so a method that vanished
    here would look exactly like a collector that never recorded one.
    """
    import json

    from laclaugpt_data_collection.store import CollectionStore

    store = CollectionStore(tmp_path / "data")
    try:
        record = capture_to_record(_capture(collection_method="firefox"))
        payload = record.model_dump(mode="json")
        raw_ref = store.append_raw("x", {"synthetic": True})
        assert store.upsert_post(payload, raw_ref) is True
    finally:
        store.close()

    written = (tmp_path / "data" / "normalized" / "x.jsonl").read_text(encoding="utf-8")
    line = json.loads(written.strip().splitlines()[-1])
    assert line["source"]["collection_method"] == "firefox"
