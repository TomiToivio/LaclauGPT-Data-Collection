import io
import json
import sys
from types import SimpleNamespace

import httpx
import pytest
from pydantic import ValidationError

from laclaugpt_data_collection.config import Settings
from laclaugpt_data_collection.integrations.cyborg_anthropologist import (
    Register,
    Report,
    Submit,
    merge_registered_feeds,
    register_feed,
    registered_feeds,
    save_report,
    submit_urls,
)
from laclaugpt_data_collection.models import CanonicalRecord
from laclaugpt_data_collection.web_fetch import WebFetchOutcome, fetch_web_child


class MemoryCollection:
    def __init__(self):
        self.docs = {}

    def find_one(self, query):
        return self.docs.get(query["_id"])

    def count_documents(self, query):
        return len(self.docs)

    def update_one(self, query, update, *, upsert):
        key = query["_id"]
        inserted = key not in self.docs
        self.docs.setdefault(key, update["$setOnInsert"])
        return SimpleNamespace(upserted_id=key if inserted else None)

    def find(self, query):
        return SimpleNamespace(
            limit=lambda _: [
                row
                for row in self.docs.values()
                if all(row.get(key) == value for key, value in query.items())
            ]
        )


class Sink:
    def __init__(self, project_id="ai26", store_project=None):
        self.saved = {}
        self.settings = SimpleNamespace(
            run_id="fixture",
            project_id=project_id,
            mongodb_database="laclaugpt",
            distributed_namespace=SimpleNamespace(
                mongo_collection=lambda kind: f"{project_id}__{kind}"
            ),
        )
        self.records = SimpleNamespace(
            project_id=store_project if store_project is not None else project_id,
            database="laclaugpt",
            collection=f"{project_id}__records",
            contains=lambda url, **_: url in self.saved,
            document_id=lambda url, **_: (f"doc-{url}" if url in self.saved else None),
        )

    def ingest_with_status(self, data):
        record = CanonicalRecord.model_validate(
            {k: v for k, v in data.items() if k in CanonicalRecord.model_fields}
        )
        self.saved[record.source_url] = data
        return record, True


def test_submit_real_canonical_record_and_skip_duplicate():
    sink = Sink()
    request = Submit.model_validate(
        {
            "operation": "collection.submit_urls",
            "task_id": "fixture",
            "candidates": [
                {
                    "url": "https://example.invalid/post",
                    "discovered_via": "https://example.invalid/news",
                    "arena": "grassroots",
                    "reason": "Previously unseen labour claim",
                }
            ],
        }
    )

    def fetch(url, parent, **kwargs):
        assert kwargs["text_only"]
        record = CanonicalRecord(
            source_url=url,
            content={"text": "AI and workers' rights."},
            source={"platform": "web", "created_at": "2026-10-01T00:00:00Z"},
        )
        return WebFetchOutcome(url, record)

    result = submit_urls(request, sink, fetch=fetch)
    assert result[0]["status"] == "inserted"
    assert result[0]["handoff_key"]
    assert result[0]["handoff_status"] == "ready"
    assert result[0]["handoff_reason"]
    assert sink.saved["https://example.invalid/post"]["source"]["raw_metadata"]["discovered_by"]
    duplicate = submit_urls(request, sink, fetch=fetch)[0]
    assert duplicate["status"] == "already_present"
    assert duplicate["document_id"] == result[0]["document_id"]
    assert duplicate["handoff_status"] == "unknown"


def _submit_request(**overrides):
    payload = {
        "operation": "collection.submit_urls",
        "task_id": "fixture",
        "candidates": [
            {
                "url": "https://example.invalid/post",
                "discovered_via": "https://example.invalid/news",
                "arena": "grassroots",
                "reason": "Fixture",
            }
        ],
    }
    payload.update(overrides)
    return Submit.model_validate(payload)


def test_submit_study_defaults_to_ai26_and_rejects_unsupported_studies():
    assert _submit_request().study == "ai26"
    with pytest.raises(ValidationError):
        _submit_request(study="fi27")


def test_submit_refuses_a_study_that_does_not_match_the_configured_project():
    # Issue #642: an AI26 request on an FI27 runtime must not be written to fi27__records.
    sink = Sink(project_id="fi27")
    with pytest.raises(ValueError, match="does not match configured project"):
        submit_urls(_submit_request(), sink)
    assert not sink.saved


def test_submit_refuses_a_store_that_belongs_to_another_project():
    sink = Sink(project_id="ai26", store_project="fi27")
    with pytest.raises(ValueError, match="record store project"):
        submit_urls(_submit_request(), sink)
    assert not sink.saved


def test_submit_reports_the_route_and_reads_the_document_id_back():
    sink = Sink()

    def fetch(url, parent, **kwargs):
        return WebFetchOutcome(
            url,
            CanonicalRecord.model_validate(
                {
                    "source_url": url,
                    "content": {"text": "AI."},
                    "source": {"platform": "web", "created_at": "2026-10-01T00:00:00Z"},
                }
            ),
        )

    result = submit_urls(_submit_request(), sink, fetch=fetch)[0]
    assert result["project_id"] == "ai26"
    assert result["database"] == "laclaugpt"
    assert result["collection"] == "ai26__records"
    assert result["document_id"] == "doc-https://example.invalid/post"


def test_submit_refuses_a_mismatched_physical_collection():
    sink = Sink()
    sink.records.collection = "fi27__records"
    with pytest.raises(ValueError, match="database/collection"):
        submit_urls(_submit_request(), sink)
    assert not sink.saved


def test_submit_cannot_report_success_without_readback():
    sink = Sink()
    sink.records.document_id = lambda url, **kwargs: None
    sink.saved["https://example.invalid/post"] = {}
    result = submit_urls(_submit_request(), sink)[0]
    assert result["status"] == "unavailable"
    assert result["reason"] == "readback_not_verified"


def test_submit_cli_readback_at_reported_location(monkeypatch, capsys):
    from laclaugpt_data_collection.integrations import cyborg_anthropologist as agent

    sink = Sink()
    settings = Settings(
        project_id="ai26", ai26_hermes_enabled=True, mongodb_uri="mongodb://localhost:27017"
    )

    def fetch(url, parent, **kwargs):
        return WebFetchOutcome(
            url,
            CanonicalRecord(
                source_url=url,
                content={"text": "AI."},
                source={"platform": "web", "created_at": "2026-10-01T00:00:00Z"},
            ),
        )

    monkeypatch.setattr(agent, "Settings", lambda: settings)
    monkeypatch.setattr(agent, "DistributedCaptureSink", lambda _: sink)
    monkeypatch.setattr(
        agent, "submit_urls", lambda request, store: submit_urls(request, store, fetch=fetch)
    )
    monkeypatch.setattr(sys, "stdin", io.StringIO(_submit_request().model_dump_json()))
    assert agent.main() == 0
    result = json.loads(capsys.readouterr().out)["result"][0]
    assert result["status"] == "inserted"
    assert (result["database"], result["collection"]) == ("laclaugpt", "ai26__records")
    assert result["document_id"] == sink.records.document_id(
        result["source_url"], collection_id=result["project_id"]
    )


def test_undated_candidate_not_submitted():
    sink = Sink()
    request = Submit.model_validate(
        {
            "operation": "collection.submit_urls",
            "task_id": "fixture",
            "candidates": [
                {
                    "url": "https://example.invalid/post",
                    "discovered_via": "https://example.invalid/news",
                    "arena": "grassroots",
                    "reason": "Fixture",
                }
            ],
        }
    )
    result = submit_urls(
        request,
        sink,
        fetch=lambda url, *args, **kwargs: WebFetchOutcome(
            url, CanonicalRecord(source_url=url, content={"text": "AI."})
        ),
    )
    assert result[0]["status"] == "unavailable"
    assert result[0]["handoff_status"] != "ready"
    assert result[0]["handoff_reason"]
    assert not sink.saved


def test_verified_feed_registration_and_scraper_overlay(monkeypatch):
    registry = MemoryCollection()
    request = Register(
        operation="collection.register_source",
        task_id="fixture",
        homepage="https://example.invalid/",
        feed_url="https://example.invalid/rss.xml",
        arena="elites",
        reason="Missing source family",
    )
    monkeypatch.setitem(
        sys.modules, "feedparser", SimpleNamespace(parse=lambda _: SimpleNamespace(version="rss20"))
    )
    kwargs = {
        "fetch": lambda url: (
            url,
            '<link rel="alternate" type="application/rss+xml" href="/rss.xml">',
        ),
        "host_validator": lambda _: True,
        "feed_fetch": lambda _: b"<rss/>",
    }
    assert register_feed(request, registry, **kwargs)["status"] == "registered"
    assert register_feed(request, registry, **kwargs)["status"] == "already_registered"
    merged = merge_registered_feeds([], registry)
    assert merged[0]["feed_url"] == request.feed_url
    assert merged[0]["agent_registered"] is True
    assert len(merge_registered_feeds(merged, registry)) == 1
    assert registered_feeds(Settings(ai26_hermes_enabled=False), []) == []
    with pytest.raises(ValueError, match="not advertised"):
        register_feed(
            request.model_copy(update={"feed_url": "https://example.invalid/other.xml"}),
            registry,
            **kwargs,
        )


def test_report_idempotency_and_separation():
    store = MemoryCollection()
    report = Report.model_validate(
        {
            "operation": "collection.field_report",
            "task_id": "fixture",
            "window_start": "2026-10-01T00:00:00Z",
            "window_end": "2026-10-02T00:00:00Z",
            "paper_revision": "fixture",
            "searches": [],
            "observations": [
                {
                    "interpretation": "Candidate frontier",
                    "evidence_urls": ["https://example.invalid/post"],
                    "uncertainty": "Single source; needs comparison",
                    "alternative_readings": ["A policy disagreement, not antagonism"],
                    "evidence_spans": ["workers rights"],
                    "attributed_speakers": ["Fixture speaker"],
                }
            ],
            "research_questions": ["How is AI articulated?"],
            "model_revision": "fixture-model",
            "prompt_revision": "fixture-prompt",
            "coverage_gaps": [],
            "ingestion_outcomes": [],
            "source_registrations": [],
            "limitations": ["No new source found"],
        }
    )
    key = save_report(report, store)
    assert save_report(report, store) == key
    assert store.docs[key]["kind"] == "ethnographic_fieldnote"
    assert store.docs[key]["review_status"] == "provisional"
    assert store.docs[key]["observations"][0]["alternative_readings"]
    assert store.docs[key]["research_questions"]
    assert store.docs[key]["model_revision"] == "fixture-model"


def test_text_only_fetch_rejects_binary_before_parsing():
    transport = httpx.MockTransport(
        lambda _: httpx.Response(
            200, headers={"content-type": "application/pdf"}, content=b"%PDF-1.5"
        )
    )
    result = fetch_web_child(
        "https://example.invalid/document",
        CanonicalRecord(source_url="https://example.invalid/"),
        transport=transport,
        host_validator=lambda _: True,
        text_only=True,
    )
    assert result.record is None
    assert (
        result.error == "unsupported_content_type:application/pdf"
        or result.error == "non_text_response"
    )


def test_registered_feed_used_by_ordinary_rss_collector(monkeypatch):
    from laclaugpt_data_collection.server_runner import collect_rss_records

    class Entry(dict):
        def __getattr__(self, key):
            return self.get(key, "")

    feed = {
        "name": "hermes_fixture",
        "feed_url": "https://example.invalid/rss.xml",
        "arena": "grassroots",
        "agent_registered": True,
    }
    entry = Entry(
        id="fixture",
        link="https://example.invalid/new",
        title="AI discussion",
        summary="AI policy and labour discourse",
        published="Thu, 01 Oct 2026 10:00:00 GMT",
    )
    monkeypatch.setattr(
        "laclaugpt_data_collection.integrations.agent_feed.fetch_feed_bytes",
        lambda url: b"<rss/>",
    )
    monkeypatch.setitem(
        sys.modules,
        "feedparser",
        SimpleNamespace(parse=lambda body: SimpleNamespace(entries=[entry], feed={})),
    )
    records, _ = collect_rss_records([feed], collection_id="ai26", worker_id="fixture")
    assert records[0].source_url == entry.link
    assert records[0].source.raw_metadata["arena"] == "grassroots"
