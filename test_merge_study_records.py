"""Tests for tools/merge_study_records.py (FI27 -> AI26 consolidation, #651)."""

from __future__ import annotations

import importlib.util
import pathlib

MODULE_PATH = pathlib.Path(__file__).resolve().parents[1] / "tools" / "merge_study_records.py"
spec = importlib.util.spec_from_file_location("merge_study_records", MODULE_PATH)
merge = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(merge)


class FakeCollection:
    """Minimal in-memory stand-in for a pymongo collection."""

    def __init__(self, documents=None):
        self.documents = list(documents or [])

    @staticmethod
    def _matches(doc, query):
        for key, expected in query.items():
            if key == "merge.source_document_id":
                if (doc.get("merge") or {}).get("source_document_id") != expected:
                    return False
            elif doc.get(key) != expected:
                return False
        return True

    def find_one(self, query, projection=None):
        for doc in self.documents:
            if self._matches(doc, query):
                return {"_id": doc.get("_id")}
        return None

    def insert_many(self, documents, ordered=False):
        self.documents.extend(documents)
        return object()

    def count_documents(self, query):
        return sum(1 for doc in self.documents if self._matches(doc, query))


def _fi27_document(url="https://yle.fi/a/1", collection_id="fi27"):
    return {
        "_id": f"fi27-{url.rsplit('/', 1)[-1]}",
        "project_id": "fi27",
        "collection_id": collection_id,
        "source_url": url,
        "source": {"platform": "rss", "raw_metadata": {"feed": "yle"}},
        "provenance": [{"stage": "collection", "run_id": "fi27-run-1"}],
        "content": {"text": "uutinen"},
    }


def test_merged_payload_preserves_legacy_identity_and_appends_provenance():
    payload = merge.merged_payload(
        _fi27_document(), target="ai26", run_id="run-42", merged_at="2026-12-08T00:00:00+00:00"
    )

    assert payload["project_id"] == "ai26"
    assert payload["collection_id"] == "ai26"
    assert payload["merge"] == {
        "target_study": "ai26",
        "source_study": "fi27",
        "source_collection": "fi27__records",
        "source_document_id": "fi27-1",
        "merged_at": "2026-12-08T00:00:00+00:00",
        "run_id": "run-42",
        "tool": merge.TOOL,
    }
    raw = payload["source"]["raw_metadata"]
    assert raw["legacy_project_id"] == "fi27"
    assert raw["legacy_collection_id"] == "fi27"
    assert raw["feed"] == "yle"  # untouched metadata survives
    assert payload["provenance"][0]["stage"] == "collection"
    assert payload["provenance"][-1]["stage"] == "merge"
    assert payload["provenance"][-1]["run_id"] == "run-42"
    assert "_id" not in payload


def test_plan_is_idempotent_and_respects_an_existing_target_url():
    already_merged = merge.merged_payload(
        _fi27_document("https://yle.fi/a/2"), target="ai26", run_id="earlier"
    )
    target = FakeCollection([already_merged])

    result = merge.plan(
        [_fi27_document("https://yle.fi/a/2"), _fi27_document("https://yle.fi/a/1")],
        target_collection=target,
        target="ai26",
        run_id="run-43",
    )

    assert result["counts"]["scanned"] == 2
    assert result["counts"]["skip_already_merged"] == 1
    assert result["counts"]["insert"] == 1
    assert result["documents"][0]["source_url"] == "https://yle.fi/a/1"


def test_plan_skips_a_url_the_target_already_holds_as_its_own_record():
    target = FakeCollection(
        [{"_id": "ai26-9", "collection_id": "ai26", "source_url": "https://yle.fi/a/1"}]
    )
    result = merge.plan(
        [_fi27_document("https://yle.fi/a/1")],
        target_collection=target,
        target="ai26",
        run_id="run-44",
    )
    assert result["counts"]["skip_url_present"] == 1
    assert result["counts"]["insert"] == 0


def test_misrouted_record_keeps_both_ids_for_the_audit():
    """fi27__records held two documents stamped collection_id=ai26 (#642). The merge
    must not launder that: the original metadata stays visible."""
    payload = merge.merged_payload(
        _fi27_document("https://ai.gov.gr/x", collection_id="ai26"),
        target="ai26",
        run_id="run-45",
        merged_at="2026-12-08T00:00:00+00:00",
    )
    assert payload["merge"]["source_study"] == "fi27"
    assert payload["source"]["raw_metadata"]["legacy_collection_id"] == "ai26"
    assert payload["collection_id"] == "ai26"
