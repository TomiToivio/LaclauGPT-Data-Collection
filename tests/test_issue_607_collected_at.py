"""Regression tests for the #607 collection-timestamp gap.

Measured on the shared store on 2026-12-06: 22 507 of 24 500 AI26 records and
**all** 57 FI27 records stored ``source.collected_at: null``, even though every
collector already stamps ``collection_provenance.captured_at``. The canonical
contract requires a collection timestamp, so a collector that knows only when it
fetched must still record that fact.

These tests are synthetic: no network, no database.
"""

from __future__ import annotations

from datetime import datetime

from laclaugpt_data_collection.models import CollectionProvenance, NormalizedRecord


def _record(**overrides):
    kwargs = dict(
        document_id="synthetic-1",
        platform="rss",
        source_url="https://example.invalid/synthetic/1",
        text="Synthetic body",
        raw_payload={"synthetic": True},
        raw_content_type="application/json",
        collection_provenance=CollectionProvenance(module="rss-feedparser"),
    )
    kwargs.update(overrides)
    return NormalizedRecord(**kwargs)


def test_collected_at_falls_back_to_capture_time():
    """A collector that omits collected_at must not produce a null collection time."""
    record = _record()
    assert record.source.collected_at, "collection time must not be null"
    datetime.fromisoformat(record.source.collected_at)  # must parse as ISO-8601


def test_explicit_collected_at_is_not_overwritten():
    record = _record(collected_at="2020-01-01T00:00:00+00:00")
    assert record.source.collected_at == "2020-01-01T00:00:00+00:00"


def test_source_publication_time_is_never_used_as_collection_time():
    """The two are different facts; a publication date must not become a capture stamp."""
    published = "Sun, 06 Dec 2026 18:02:00 GMT"
    record = _record(timestamp=published)
    assert record.source.created_at == published
    assert record.source.collected_at != published


def test_no_provenance_means_no_invented_timestamp():
    """Without a capture time there is nothing to record, so it stays explicit."""
    record = NormalizedRecord(
        document_id="synthetic-2",
        platform="rss",
        source_url="https://example.invalid/synthetic/2",
        text="Synthetic body",
    )
    assert record.source.collected_at is None


def test_collected_at_survives_into_the_stored_payload():
    """The value must reach the persisted document, not just the in-memory object."""
    payload = _record().model_dump(mode="json")
    assert payload["source"]["collected_at"]
