"""The shared MongoDB source-record contract at the Collection boundary (#774).

The shared schema is `LaclauGPT/schemas/mongodb_source_record_v1.json` (#438): flat `source_*` fields with
BSON `date` types. Collection's own canonical record is nested, so the two shapes meet in exactly one place —
`source_record_compat` — and these tests hold that place to the schema.

What is pinned here:

* the projection covers the schema's whole required set, and its required-key list still matches the vendored
  copy of the upstream list (a drift in either repository fails here);
* `source_url` is the identity and survives the round trip unchanged; the platform id is a **string**;
* the three date fields are `datetime` (what pymongo encodes as a BSON date), and an unknown publication date
  **fails closed** instead of becoming "now";
* the full raw payload survives as `source_json`, unknown input fields are preserved rather than dropped, and
  projecting twice is idempotent;
* nothing here touches a database, a network or a file outside the fixtures.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from laclaugpt_data_collection.models import CanonicalRecord, MediaReference
from laclaugpt_data_collection.source_record_compat import (
    DATE_FIELDS,
    SOURCE_RECORD_REQUIRED,
    SourceRecordContractError,
    from_source_record,
    to_source_record,
)

FIXTURE = Path(__file__).parent / "fixtures/mongodb_source_record_v1.required.json"
NOW = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)


def _record(**overrides: object) -> CanonicalRecord:
    base: dict[str, object] = dict(
        source_url="https://example.org/posts/1?utm_source=x#frag",
        source_native_ids={"native_id": "881122"},
        source={
            "platform": "example",
            "author": "researcher_handle",
            "author_fullname": "Example Author",
            "created_at_iso": "2026-12-15T08:30:00+02:00",
            "collection_method": "http-fetch",
        },
        content={
            "title": "A synthetic post",
            "text": "Synthetic body text for the contract test.",
            "media_references": [
                MediaReference(
                    kind="video",
                    url="https://cdn.example.org/v.mp4",
                    object_ref="ai26/media/v.mp4",
                    local_ref="data/media/v.mp4",
                )
            ],
        },
        raw_capture={"payload": {"html": "<p>raw</p>", "headers": {"content-type": "text/html"}}},
        provenance=[{"captured_at": "2026-12-15T09:00:00Z", "collector": "test"}],
    )
    base.update(overrides)
    return CanonicalRecord.model_validate(base)


def test_required_list_matches_the_vendored_schema():
    vendored = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert tuple(vendored["required"]) == SOURCE_RECORD_REQUIRED
    assert tuple(vendored["bson_date_fields"]) == DATE_FIELDS


def test_projection_covers_every_required_field():
    document = to_source_record(_record(), project="ai26", now=NOW)
    assert set(SOURCE_RECORD_REQUIRED) <= set(document)
    # The schema is additionalProperties: true, so extra keys are allowed but must not be invented here.
    assert set(document) == set(SOURCE_RECORD_REQUIRED)


def test_identity_is_the_canonical_url_and_the_platform_id_is_a_string():
    record = _record()
    document = to_source_record(record, project="ai26", now=NOW)
    assert document["source_url"] == record.source_url  # canonicalized once, in the model
    assert document["source_id"] == "881122"
    assert isinstance(document["source_id"], str)


def test_date_fields_are_datetimes_in_utc():
    document = to_source_record(_record(), project="ai26", now=NOW)
    for field in DATE_FIELDS:
        assert isinstance(document[field], datetime), field
        assert document[field].tzinfo is not None, field
        assert document[field].utcoffset() == timedelta(0), field
    assert document["source_date"] == datetime(2026, 12, 15, 6, 30, tzinfo=UTC)
    assert document["source_updated_date"] == NOW


def test_an_unknown_publication_date_fails_closed():
    record = _record(source={"platform": "example", "author": "a"})
    with pytest.raises(SourceRecordContractError):
        to_source_record(record, project="ai26", now=NOW)


def test_an_unparseable_date_fails_closed():
    record = _record(source={"platform": "example", "created_at": "sometime last week"})
    with pytest.raises(SourceRecordContractError):
        to_source_record(record, project="ai26", now=NOW)


def test_a_missing_project_is_refused():
    with pytest.raises(SourceRecordContractError):
        to_source_record(_record(), project="   ", now=NOW)


def test_raw_payload_and_media_are_carried():
    document = to_source_record(_record(), project="ai26", now=NOW)
    assert document["source_json"] == {
        "html": "<p>raw</p>",
        "headers": {"content-type": "text/html"},
    }
    assert document["source_multimodal_url"] == "https://cdn.example.org/v.mp4"
    assert document["source_multimodal_allas"] == "ai26/media/v.mp4"
    assert document["source_multimodal_downloaded"] is True


def test_no_media_leaves_the_media_fields_null():
    document = to_source_record(
        _record(content={"title": "t", "text": "b"}), project="ai26", now=NOW
    )
    assert document["source_multimodal_url"] is None
    assert document["source_multimodal_allas"] is None
    assert document["source_multimodal_downloaded"] is None


def test_projection_is_idempotent():
    record = _record()
    first = to_source_record(record, project="ai26", now=NOW)
    second = to_source_record(record, project="ai26", now=NOW)
    assert first == second


def test_round_trip_preserves_identity_and_payload():
    document = to_source_record(_record(), project="ai26", now=NOW)
    back = from_source_record(document)
    assert back.source_url == document["source_url"]
    assert back.source_native_ids["native_id"] == "881122"
    assert back.raw_capture.payload == document["source_json"]
    assert back.source.platform == "example"
    again = to_source_record(back, project="ai26", now=NOW)
    assert again["source_url"] == document["source_url"]
    assert again["source_id"] == document["source_id"]


def test_unknown_fields_survive_the_import():
    document = to_source_record(_record(), project="ai26", now=NOW)
    document["legacy_store_field"] = {"kept": True}
    back = from_source_record(document)
    assert back.legacy["source_record"] == {"legacy_store_field": {"kept": True}}


def test_import_refuses_a_missing_identity_or_date():
    document = to_source_record(_record(), project="ai26", now=NOW)
    broken = dict(document)
    broken.pop("source_url")
    with pytest.raises(SourceRecordContractError):
        from_source_record(broken)

    broken = dict(document)
    broken["source_date"] = None
    with pytest.raises(SourceRecordContractError):
        from_source_record(broken)


def test_mongo_contract_ingest_and_replay():
    import mongomock

    from laclaugpt_data_collection.storage.mongodb import MongoRecordStore

    store = MongoRecordStore("mongodb://localhost", "test", "records", "sample",
                             client_factory=mongomock.MongoClient, source_contract=True)
    record = _record()
    assert store.upsert(record)
    collection = store._collection
    first = collection.find_one()
    collection.update_one({}, {"$set": {"source_researcher_note": "keep", "analysis.x": 1,
                                         "review.status": "checked"}})
    store.upsert_many([record, record])
    row = collection.find_one()
    assert collection.count_documents({}) == 1
    assert row["source_added_date"] == first["source_added_date"]
    assert row["source_researcher_note"] == "keep"
    assert row["source_json"] == record.raw_capture.payload
    assert row["source_id"] == "881122"
    assert from_source_record(row).source_url == record.source_url
    restored = store.from_document(row)
    assert restored.analysis["x"] == 1 and restored.review["status"] == "checked"
    for missing in ({"source_native_ids": {}}, {"raw_capture": {}},
                    {"source": {"collected_at": "2026-01-01T10:00:00Z"}}):
        with pytest.raises(SourceRecordContractError):
            store.upsert(_record(**missing))
    assert collection.count_documents({}) == 1


def test_analysis_export_keeps_collection_extensions():
    from laclaugpt_data_collection.storage.mongodb import MongoRecordStore

    record = _record()
    data = MongoRecordStore.analysis_document(record.model_dump(mode="json"))
    assert "created_at_iso" not in data["source"]
    assert data["legacy"]["collection_extensions"]["created_at_iso"] == record.source.created_at_iso
    assert data["raw_capture"]["payload"] == record.raw_capture.payload
