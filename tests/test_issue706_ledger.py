"""Issue #706: ledger intake numbers and guarded handoff publication re-derivation."""
from __future__ import annotations

import json

from laclaugpt_data_collection.storage.remote import MongoRecordStore
from tools.backfill_x_handoff_published_at import derive_published_at
from tools.collection_health import platform_coverage, render_markdown


def test_platform_coverage_carries_intake_columns():
    rows = [{
        "platform": "instagram", "records": 10, "last_24h": 7,
        "newly_24h": 4, "restamped_24h": 3, "handoff_ready_24h": 0,
        "newest_capture": "now",
    }]
    warnings = []
    result = platform_coverage("ai26", rows, warnings)
    row = next(r for r in result if r["platform"] == "instagram")
    assert row["state"] == "fresh"
    assert row["newly_24h"] == 4
    assert row["restamped_24h"] == 3
    assert row["handoff_ready_24h"] == 0
    assert any("systematically non-analysis-ready" in w for w in warnings)


def test_platform_coverage_does_not_warn_when_captured_is_analysis_ready():
    rows = [{
        "platform": "rss", "records": 10, "last_24h": 7,
        "newly_24h": 7, "restamped_24h": 0, "handoff_ready_24h": 7,
        "newest_capture": "now",
    }]
    warnings = []
    result = platform_coverage("ai26", rows, warnings)
    row = next(r for r in result if r["platform"] == "rss")
    assert row["handoff_ready_24h"] == 7
    assert not any("0 analysis-ready" in w for w in warnings)


def test_render_markdown_reports_intake_and_handoff_gaps():
    report = {
        "generated_at": "2026-12-09T00:00:00+00:00", "host": "NooPunk",
        "corpus": {
            "ai26": {
                "present": True, "total": 100, "last_24h": 40,
                "newly_captured_24h": 25, "restamped_24h": 15,
                "handoff_ready_24h": 5, "newest_capture": "2026-12-09T00:00:00Z",
                "newest_age_hours": 1.0,
                "platforms": [{
                    "platform": "x", "records": 50, "last_24h": 30,
                    "newly_24h": 20, "restamped_24h": 10,
                    "handoff_ready_24h": 5, "newest_capture": "2026-12-09T00:00:00Z",
                }],
                "handoff_gaps_24h": [
                    {"platform": "instagram", "reason": "missing_source_publication_time",
                     "records": 7},
                ],
                "arena_coverage": {"status": "unverified"},
            },
        },
        "revisions": None,
        "backends": {}, "units": {}, "windows": {}, "laskin": {},
        "warnings": [],
    }
    text = render_markdown(report)
    assert "| newly | re-stamped | handoff ready |" in text
    assert "new 20/ready 5" in text
    assert "handoff gaps in 24h: instagram: missing_source_publication_time=7" in text


class _TestStore(MongoRecordStore):
    """Store shim that never runs the real constructor or index creation."""

    @property
    def collection(self) -> str:
        return "ai26__records"


class _FakeCollection:
    def __init__(self) -> None:
        self.updates: list[tuple[str, str]] = []
        self.matches: list[bool] = []

    def update_one(self, query, update) -> "_Modified":
        self.updates.append((json_dumps(query), json_dumps(update)))
        matched = bool(query.get("handoff.published_at", {"$in": []})["$in"])
        self.matches.append(matched)
        return _Modified(1 if matched else 0)


class _Modified:
    def __init__(self, modified: int) -> None:
        self.modified_count = modified


def json_dumps(value):
    return json.dumps(value, default=str, sort_keys=True)


def _store_with(col: _FakeCollection) -> MongoRecordStore:
    store = _TestStore.__new__(_TestStore)
    store.project_id = "ai26"
    store._collection = col
    return store


def test_apply_handoff_published_guards_existing_value():
    col = _FakeCollection()
    store = _store_with(col)
    result = store.apply_ai26_handoff_published_at(
        {"_id": "d1"}, published_at="2026-09-15T10:00:00+00:00", provenance={"run_id": "r1"})
    assert result is True
    query = json.loads(col.updates[0][0])
    update = json.loads(col.updates[0][1])
    assert query["handoff.published_at"] == {"$in": [None, ""]}
    assert update["$set"] == {"handoff.published_at": "2026-09-15T10:00:00+00:00"}
    assert update["$push"]["provenance"] == {"run_id": "r1"}


def test_apply_handoff_published_rejects_non_ai26_namespace():
    store = _TestStore.__new__(_TestStore)
    store.project_id = "fi27"
    try:
        store.ai26_handoff_published_candidates()
    except ValueError as exc:
        assert "AI26 record namespace required" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("expected ValueError")


def test_apply_handoff_published_requires_value():
    store = _store_with(_FakeCollection())
    try:
        store.apply_ai26_handoff_published_at({"id": "d"}, published_at="", provenance={})
    except ValueError as exc:
        assert "published_at must be" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("expected ValueError")


def test_derive_published_at_from_repaired_source_time():
    doc = {
        "source_url": "https://x.com/a/status/1",
        "source": {"platform": "x", "created_at": "2026-10-01T12:00:00Z"},
        "content": {"text": "hello"},
        "raw_capture": {"payload": {}},
    }
    published = derive_published_at(doc)
    assert published is not None
    assert published.startswith("2026-10-01T12:00:00")


def test_derive_published_at_none_when_source_time_missing():
    doc = {
        "source_url": "https://x.com/a/status/1",
        "source": {"platform": "x", "created_at": None},
        "content": {"text": "hello"},
        "raw_capture": {"payload": {}},
    }
    assert derive_published_at(doc) is None