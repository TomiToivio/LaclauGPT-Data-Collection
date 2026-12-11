"""AIID snapshot collector: mapping, epistemic status and the text-licence decision."""

from __future__ import annotations

from pathlib import Path

import pytest
from bson import encode

from laclaugpt_data_collection.collectors.aiid import (
    SNAPSHOT_INDEX_URL,
    load_snapshot,
    snapshot_id_from_path,
    snapshot_manifest,
)


def _write_bson(path: Path, docs: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as handle:
        for doc in docs:
            handle.write(encode(doc))


def _incident(**over) -> dict:
    doc = {
        "incident_id": "1",
        "title": "Robot injures worker",
        "description": "A warehouse robot collided with a worker.",
        "date": "2021-06-01",
        "reports": [1, 2],
        "Alleged deployer of AI system": ["acme"],
        "Alleged developer of AI system": ["acme-labs"],
        "Alleged harmed or nearly harmed parties": ["worker"],
        "editor_notes": "Editor summary.",
    }
    doc.update(over)
    return doc


def _report(**over) -> dict:
    doc = {
        "report_number": 1,
        "title": "Robot accident at warehouse",
        "url": "https://news.example/robot",
        "source_domain": "news.example",
        "date_published": "2021-06-02 00:00:00",
        "language": "en",
        "plain_text": "A warehouse robot collided with a worker on Tuesday.",
        "authors": ["A. Reporter"],
        "is_incident_report": True,
    }
    doc.update(over)
    return doc


def _snapshot(tmp_path: Path, incidents: list[dict], reports: list[dict]) -> Path:
    root = tmp_path / "mongodump_full_snapshot"
    _write_bson(root / "aiidprod" / "incidents.bson", incidents)
    _write_bson(root / "aiidprod" / "reports.bson", reports)
    return root


def test_snapshot_id_comes_from_the_dump_filename() -> None:
    assert snapshot_id_from_path("backup-20261207100658.tar.bz2") == "20261207100658"
    with pytest.raises(ValueError, match="not an AIID snapshot filename"):
        snapshot_id_from_path("dump.tar.bz2")


def test_an_incident_says_its_text_is_an_editor_summary(tmp_path: Path) -> None:
    out = load_snapshot(
        _snapshot(tmp_path, [_incident()], []), snapshot_id="20261207100658", kinds=("incident",)
    )
    record = out["records"][0]
    meta = record.source.raw_metadata
    assert meta["text_source"] == "aiid_editor_summary"
    assert meta["editor_notes_status"] == "aiid_editor_summary"
    assert record.source.source_type == "ai_incident_summary"
    assert record.source_url.endswith("/cite/1")


def test_allegations_stay_allegations(tmp_path: Path) -> None:
    out = load_snapshot(
        _snapshot(tmp_path, [_incident()], []), snapshot_id="s1", kinds=("incident",)
    )
    meta = out["records"][0].source.raw_metadata
    assert meta["attribution_status"] == "alleged"
    assert meta["alleged_deployer"] == ["acme"]
    assert meta["alleged_harmed_parties"] == ["worker"]


def test_incident_membership_is_kept(tmp_path: Path) -> None:
    out = load_snapshot(
        _snapshot(tmp_path, [_incident()], []), snapshot_id="s1", kinds=("incident",)
    )
    record = out["records"][0]
    assert record.source.raw_metadata["report_numbers"] == [1, 2]
    assert record.source_native_ids["report_numbers"] == "1,2"


def test_reports_store_no_publisher_text_by_default(tmp_path: Path) -> None:
    out = load_snapshot(
        _snapshot(tmp_path, [_incident()], [_report()]), snapshot_id="s1", kinds=("report",)
    )
    record = out["records"][0]
    meta = record.source.raw_metadata
    assert meta["text_completeness"] == "metadata_only"
    assert meta["text_licence"] == "not_stored"
    assert "collided with a worker" not in (record.content.text or "")


def test_a_metadata_only_record_cannot_smuggle_text_in_its_raw_payload(tmp_path: Path) -> None:
    """The decision has to hold in the payload too, not only in the visible field."""
    out = load_snapshot(
        _snapshot(tmp_path, [_incident()], [_report()]), snapshot_id="s1", kinds=("report",)
    )
    record = out["records"][0]
    payload = record.raw_capture.payload if hasattr(record.raw_capture, "payload") else None
    dumped = str(payload if payload is not None else record.raw_capture)
    assert "collided with a worker" not in dumped


def test_text_is_stored_only_when_asked_for_and_says_whose_it_is(tmp_path: Path) -> None:
    out = load_snapshot(
        _snapshot(tmp_path, [_incident()], [_report()]),
        snapshot_id="s1",
        kinds=("report",),
        include_text=True,
    )
    record = out["records"][0]
    assert record.source.raw_metadata["text_licence"] == "publisher"
    assert "collided with a worker" in (record.content.text or "")


def test_legacy_string_encoded_fields_are_parsed(tmp_path: Path) -> None:
    """The dump mixes real lists with JSON-encoded strings; ``list("[]")`` would yield characters."""
    legacy = _report(
        report_number="3205",
        title="",
        url="",
        plain_text="",
        text="Older report body.",
        authors="[]",
        is_incident_report="False",
    )
    out = load_snapshot(
        _snapshot(tmp_path, [_incident()], [legacy]), snapshot_id="s1", kinds=("report",)
    )
    record = out["records"][0]
    assert record.source_native_ids["report_number"] == "3205"
    assert record.source_url == "https://incidentdatabase.ai/reports/3205"
    assert record.source.author == ""
    assert record.source.raw_metadata["is_incident_report"] is False
    assert (record.content.text or "")[:10] == "Older repo"


def test_a_report_with_no_url_title_or_text_is_skipped_with_a_warning(tmp_path: Path) -> None:
    out = load_snapshot(
        _snapshot(
            tmp_path, [_incident()], [_report(report_number=7, url="", title="", plain_text="")]
        ),
        snapshot_id="s1",
        kinds=("report",),
    )
    assert (
        out["records"] == [] and out["warnings"] and "no url, title or text" in out["warnings"][0]
    )


def test_a_malformed_incident_is_reported_not_silently_dropped(tmp_path: Path) -> None:
    out = load_snapshot(
        _snapshot(tmp_path, [{"incident_id": ""}], []), snapshot_id="s1", kinds=("incident",)
    )
    assert out["records"] == [] and "incident skipped" in out["warnings"][0]


def test_loading_is_deterministic(tmp_path: Path) -> None:
    root = _snapshot(
        tmp_path,
        [_incident(incident_id="2"), _incident(incident_id="1")],
        [_report(report_number=9), _report(report_number=3)],
    )
    first = [r.document_id for r in load_snapshot(root, snapshot_id="s1")["records"]]
    second = [r.document_id for r in load_snapshot(root, snapshot_id="s1")["records"]]
    assert (
        first == second == ["aiid-incident-1", "aiid-incident-2", "aiid-report-3", "aiid-report-9"]
    )


def test_every_record_names_the_snapshot_it_came_from(tmp_path: Path) -> None:
    out = load_snapshot(
        _snapshot(tmp_path, [_incident()], [_report()]), snapshot_id="20261207100658"
    )
    assert all(r.source.raw_metadata["aiid_snapshot"] == "20261207100658" for r in out["records"])
    assert all(
        SNAPSHOT_INDEX_URL == r.source.raw_metadata["aiid_snapshot_index"] for r in out["records"]
    )


def test_manifest_counts_and_hashes_the_snapshot(tmp_path: Path) -> None:
    manifest = snapshot_manifest(_snapshot(tmp_path, [_incident()], [_report()]))
    assert manifest["collections"]["incidents"]["documents"] == 1
    assert manifest["collections"]["reports"]["sha256"]


def test_embedding_vectors_are_not_carried_into_the_corpus(tmp_path: Path) -> None:
    heavy = _report(embedding={"vector": [0.1] * 8}, tsne=[0.1, 0.2])
    out = load_snapshot(
        _snapshot(tmp_path, [_incident()], [heavy]), snapshot_id="s1", kinds=("report",)
    )
    dumped = str(out["records"][0].raw_capture)
    assert "embedding" not in dumped and "tsne" not in dumped


def test_mongo_object_ids_are_stringified_recursively(tmp_path: Path) -> None:
    """``editors`` is an array of ObjectIds; a key-level rule would leave it un-serialisable."""
    from bson import ObjectId

    doc = _incident(editors=[ObjectId(), ObjectId()], created_at=ObjectId())
    out = load_snapshot(_snapshot(tmp_path, [doc], []), snapshot_id="s1", kinds=("incident",))
    record = out["records"][0]
    payload = (
        record.raw_capture.payload if hasattr(record.raw_capture, "payload") else record.raw_capture
    )
    text = str(payload)
    assert "ObjectId" not in text
    # and the record serialises as JSON, which is the point
    record.model_dump_json()


# --------------------------------------------------------------------------- feed
#
# The feed is the cheap path: one request, the 100 most recent reports, and the numeric ids only inside the
# citation link. These tests pin the mapping so a change in the feed's shape fails here rather than silently
# producing records without an incident.

_FEED_XML = """<?xml version="1.0" encoding="UTF-8"?>
<rss xmlns:dc="http://purl.org/dc/elements/1.1/" version="2.0">
  <channel>
    <title>AI Incident Database RSS Feed</title>
    <link>https://incidentdatabase.ai</link>
    <lastBuildDate>Wed, 09 Dec 2026 19:00:12 GMT</lastBuildDate>
    <item>
      <title>Invoice fraud campaign adds prompt injection</title>
      <description>AIID editor's note: safety note. (https://incidentdatabase.ai/cite/1883#8565)</description>
      <link>https://example.org/invoice-fraud</link>
      <guid isPermaLink="false">4430c269-c222-5b9b-a798-c0a98cb33b73</guid>
      <pubDate>Tue, 08 Dec 2026 00:00:00 GMT</pubDate>
    </item>
    <item>
      <title>A model without a citation</title>
      <description>AIID editor's note: no link here.</description>
      <link>https://example.org/no-citation</link>
      <guid isPermaLink="false">6ba7891a-fb3b-519e-a82d-600e30505566</guid>
      <pubDate>Mon, 07 Dec 2026 00:00:00 GMT</pubDate>
    </item>
  </channel>
</rss>
"""


def test_citation_ids_reads_the_incident_and_report_numbers():
    from laclaugpt_data_collection.collectors.aiid import citation_ids

    note = "AIID editor's note: safety note. (https://incidentdatabase.ai/cite/1883#8565)"
    assert citation_ids(note) == ("1883", "8565")
    assert citation_ids("AIID editor's note: no citation.") == ("", "")


def test_feed_item_record_keeps_report_identity_and_the_editors_note_separate():
    feedparser = pytest.importorskip("feedparser")
    from laclaugpt_data_collection.collectors.aiid import feed_item_record

    parsed = feedparser.parse(_FEED_XML)
    record = feed_item_record(parsed.entries[0], feed_last_build="2026-12-09T19:00:12+00:00")

    assert record is not None
    # Identity is the publisher's article, not the AIID page: the link is what a reader can check.
    assert record.source_url == "https://example.org/invoice-fraud"
    assert record.document_id == "aiid-report-4430c269-c222-5b9b-a798-c0a98cb33b73"
    assert record.source_native_ids["aiid_report_guid"].startswith("4430c269")
    assert record.source_native_ids["aiid_incident_id"] == "1883"
    assert record.source_native_ids["aiid_report_id"] == "8565"
    # The stored text is the editor's note about the report, never the publisher's article.
    assert record.text.startswith("AIID editor's note")
    assert record.source.raw_metadata["text_source"] == "aiid_editor_note"
    assert record.source.raw_metadata["report_title"].startswith("Invoice fraud")
    assert (
        record.source.raw_metadata["citation_url"] == "https://incidentdatabase.ai/cite/1883#8565"
    )
    assert (
        record.collection_provenance.metadata["aiid_feed_last_build"] == "2026-12-09T19:00:12+00:00"
    )


def test_feed_item_without_a_citation_still_has_an_identity():
    feedparser = pytest.importorskip("feedparser")
    from laclaugpt_data_collection.collectors.aiid import feed_item_record

    record = feed_item_record(feedparser.parse(_FEED_XML).entries[1])
    assert record is not None
    assert record.source_url == "https://example.org/no-citation"
    assert record.source_native_ids["aiid_report_guid"].startswith("6ba7891a")
    assert "aiid_incident_id" not in record.source_native_ids
    assert record.source.raw_metadata["citation_url"] == ""


def test_feed_collector_bounds_the_window_and_reports_transport_failure():
    feedparser = pytest.importorskip("feedparser")
    from laclaugpt_data_collection.collectors.aiid import AIIDFeedCollector

    class _Stub(AIIDFeedCollector):
        def __init__(self, payload, **kwargs):
            super().__init__(**kwargs)
            self.payload = payload

        def _parse(self, url):
            if isinstance(self.payload, Exception):
                raise self.payload
            return feedparser.parse(self.payload)

    bounded = _Stub(_FEED_XML, max_items=1).collect()
    assert len(bounded.records) == 1
    assert bounded.raw_items_seen == 1

    failed = _Stub(OSError("no route")).collect()
    assert failed.records == []
    assert failed.warnings and "transport failure" in failed.warnings[0]
