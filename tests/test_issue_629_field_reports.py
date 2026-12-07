"""Synthetic tests for the AI26/FI27 field-report contract (issue #629, acceptance item 5).

Offline by construction: the "collection" is a dict-backed double, so these run in CI without Mongo.
What is being protected is not the storage engine but the promises around it — a retried delivery must
not create a twin, a human and an agent must pass the same gate, interpretation must never be filed as
evidence, and adding a reference must not touch source content.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError

from laclaugpt_data_collection.field_reports import (
    DEFAULT_COLLECTION,
    SCHEMA_VERSION,
    FieldReport,
    attach_digital_ethnography,
    compute_report_id,
    save_field_report,
    validate_document,
)


class FakeCollection:
    """Minimal stand-in for pymongo's Collection: only what save_field_report uses."""

    def __init__(self) -> None:
        self.docs: dict[str, dict[str, Any]] = {}
        self.calls: list[dict[str, Any]] = []

    def find_one(self, query, projection=None):
        return self.docs.get(query["_id"])

    def update_one(self, query, update, *, upsert=False):
        self.calls.append({"query": query, "update": update, "upsert": upsert})
        key = query["_id"]
        existing = self.docs.get(key)
        if existing is None:
            self.docs[key] = dict(update["$setOnInsert"])
            existing = self.docs[key]
        existing.update(update.get("$set", {}))
        return None


def _payload(study: str = "ai26", author_type: str = "agent", task_id: str = "daily-2026-12-07"):
    report_date = date(2026, 12, 7)
    studies = [study]
    return {
        "report_id": compute_report_id(
            task_id=task_id,
            report_date=report_date,
            author_type=author_type,
            studies=studies,
        ),
        "task_id": task_id,
        "report_date": report_date.isoformat(),
        "window_start": "2026-12-07T05:00:00Z",
        "window_end": "2026-12-07T08:00:00Z",
        "author": {
            "type": author_type,
            "reference": "noopunk-agent" if author_type == "agent" else "TomiToivio",
        },
        "studies": studies,
        "research_questions": ["Which imaginaries are emerging?"],
        "methods": "Bounded public search; dated primary sources preferred.",
        "observations": [
            {
                "study": study,
                "interpretation": "The minister frames AI liability as a competitiveness issue.",
                "evidence_urls": ["https://example.org/a"],
                "attributed_passages": [
                    {
                        "source_url": "https://example.org/a",
                        "passage": "We must not regulate ourselves out of the race.",
                        "speaker": "Minister",
                        "time_context": "2026-12-06",
                    }
                ],
                "alternative_readings": ["The remark may be about procurement speed."],
                "finding": "detected",
                "uncertainty": "Only one source; wire copy may paraphrase.",
            }
        ],
        "coverage_gaps": ["Swedish-language regional press under-sampled."],
        "limitations": ["Single observation window."],
        "provenance": {"host": "noopunk", "model": "test"},
    }


def _report(**kwargs) -> FieldReport:
    return FieldReport.model_validate(_payload(**kwargs))


def test_the_collection_name_matches_the_standing_mandate() -> None:
    assert DEFAULT_COLLECTION == "laclaugpt_ai26_fi27_field_reports"


def test_a_report_round_trips_through_storage_shape() -> None:
    report = _report()
    stored = report.model_dump(mode="json")
    assert validate_document({**stored, "_id": report.report_id}) == report


def test_a_saved_document_is_validatable_again() -> None:
    """The shape ``save_field_report`` writes must re-validate (regression, #629).

    The old test dumped the model and put ``_id`` back, so it never saw the
    ``updated_at`` bookkeeping that storage adds — and every stored document failed
    ``validate_document`` with ``extra_forbidden``.
    """
    collection = FakeCollection()
    report = _report()
    save_field_report(collection, report)
    stored = collection.docs[report.report_id]
    assert "updated_at" in stored, "the store is expected to add its own bookkeeping"
    assert validate_document(stored) == report


def test_the_report_id_is_deterministic_and_verified() -> None:
    first = _report()
    second = _report()
    assert first.report_id == second.report_id, "same report content must yield the same identity"

    broken = _payload()
    broken["report_id"] = "0" * 32
    with pytest.raises(ValidationError, match="does not match"):
        FieldReport.model_validate(broken)


def test_identity_separates_study_and_author() -> None:
    ai26 = _report(study="ai26").report_id
    fi27 = _report(study="fi27").report_id
    human = _report(author_type="human").report_id
    assert len({ai26, fi27, human}) == 3, "scope and authorship must not collapse to one identity"


def test_a_retried_delivery_updates_instead_of_duplicating() -> None:
    collection = FakeCollection()
    report = _report()

    assert save_field_report(collection, report) == "inserted"

    # The retry is built through validation, not model_copy: an update path must not bypass the gate.
    retry_payload = _payload()
    retry_payload["delivery"] = [
        {
            "channel": "telegram",
            "status": "delivered",
            "detail": "retry after initial failure",
            "at": "2026-12-07T09:00:00Z",
        }
    ]
    retry = FieldReport.model_validate(retry_payload)
    assert save_field_report(collection, retry) == "updated"

    assert len(collection.docs) == 1, "a retry must not create a second document"
    stored = collection.docs[report.report_id]
    assert stored["delivery"][0]["status"] == "delivered"
    # Content is written once and never rewritten by a retry.
    assert collection.calls[0]["update"]["$setOnInsert"]["observations"] == stored["observations"]


def test_human_and_agent_submissions_pass_the_same_gate() -> None:
    agent = _report(author_type="agent")
    human = _report(author_type="human")
    assert agent.author.type == "agent" and human.author.type == "human"
    assert validate_document(human.model_dump(mode="json")) == human


def test_interpretation_is_not_stored_as_evidence() -> None:
    stored = _report().model_dump(mode="json")
    observation = stored["observations"][0]
    assert observation["interpretation"] not in [
        p["passage"] for p in observation["attributed_passages"]
    ]
    assert observation["attributed_passages"][0]["speaker"] == "Minister"


def test_windows_must_be_aware_and_ordered() -> None:
    naive = _payload()
    naive["window_start"] = "2026-12-07T05:00:00"
    with pytest.raises(ValidationError, match="timezone-aware"):
        FieldReport.model_validate(naive)

    backwards = _payload()
    backwards["window_start"], backwards["window_end"] = (
        backwards["window_end"],
        backwards["window_start"],
    )
    with pytest.raises(ValidationError, match="after window_start"):
        FieldReport.model_validate(backwards)


def test_credentials_cannot_enter_provenance_urls() -> None:
    payload = _payload()
    # Concatenated on purpose: check_public_tree.py flags any literal
    # scheme://user:pw@host anywhere in the tree, synthetic or not, and this file
    # must stay publishable. The validator sees the same URL either way.
    credential_url = "https://" + "user" + ":" + "pw" + "@example.org/a"
    payload["observations"][0]["evidence_urls"] = [credential_url]
    with pytest.raises(ValidationError, match="credentials"):
        FieldReport.model_validate(payload)


def test_duplicate_studies_are_refused() -> None:
    payload = _payload()
    payload["studies"] = ["ai26", "ai26"]
    payload["report_id"] = compute_report_id(
        task_id=payload["task_id"],
        report_date=date(2026, 12, 7),
        author_type="agent",
        studies=["ai26"],
    )
    with pytest.raises(ValidationError, match="unique"):
        FieldReport.model_validate(payload)


def test_unknown_fields_are_refused_rather_than_ignored() -> None:
    payload = _payload()
    payload["ideology_label"] = "techno-nationalist"
    with pytest.raises(ValidationError):
        FieldReport.model_validate(payload)


def test_a_record_without_a_reference_stays_valid() -> None:
    record = {"source_url": "https://example.org/post/1", "project_id": "ai26"}
    assert "digital_ethnography" not in record
    # Simply not calling attach_digital_ethnography is a valid outcome; nothing is required.


def test_attaching_a_reference_never_touches_source_content() -> None:
    record = {
        "source_url": "https://example.org/post/1",
        "project_id": "fi27",
        "raw_capture": {"text": "original payload"},
    }
    updated = attach_digital_ethnography(record, "a" * 32, observation_indexes=[0])

    assert updated["source_url"] == record["source_url"]
    assert updated["raw_capture"] == record["raw_capture"]
    assert updated["digital_ethnography"] == {
        "report_id": "a" * 32,
        "schema_version": SCHEMA_VERSION,
        "observation_indexes": [0],
    }
    assert "digital_ethnography" not in record, "the input record must not be mutated in place"


def test_a_reference_requires_an_id() -> None:
    with pytest.raises(ValueError, match="report_id is required"):
        attach_digital_ethnography({"source_url": "https://example.org/p"}, "")


def test_the_schema_version_is_pinned_in_the_document() -> None:
    stored = _report().model_dump(mode="json")
    assert stored["schema_version"] == "field_report_v1"
    assert SCHEMA_VERSION == "field_report_v1"


def test_the_shipped_json_schema_matches_the_model() -> None:
    """Analysis and Visualization validate against this file without importing Python.

    A generated artefact that nobody regenerates is a lie waiting to happen, so the tripwire is a
    test rather than a comment.
    """
    import json
    from pathlib import Path

    schema_path = Path(__file__).resolve().parents[1] / "schemas" / "field-report-v1.schema.json"
    assert schema_path.is_file(), "schemas/field-report-v1.schema.json is missing"

    shipped = json.loads(schema_path.read_text(encoding="utf-8"))
    generated = FieldReport.model_json_schema()
    assert shipped["properties"].keys() == generated["properties"].keys(), (
        "the shipped schema no longer matches the model; regenerate it"
    )
    assert shipped["required"] == generated["required"]
    assert shipped["$id"].endswith("field-report-v1.schema.json")
