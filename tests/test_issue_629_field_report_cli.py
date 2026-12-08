"""Offline tests for the field-report emission path (issue #629).

The daily job's remaining gap was not the contract but the write: nothing turned
a report body into a stored, re-validatable document. These tests hold the
emission path to the same promises as the contract — derived identity, no twin on
retry, a read-back that a consumer could actually perform — without a database.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from laclaugpt_data_collection.field_report_cli import build_report, emit, main
from laclaugpt_data_collection.field_reports import compute_report_id


class FakeCollection:
    """The two operations ``save_field_report`` and the read-back use."""

    def __init__(self) -> None:
        self.docs: dict[str, dict[str, Any]] = {}

    def find_one(self, query, projection=None):
        return self.docs.get(query["_id"])

    def update_one(self, query, update, *, upsert=False):
        key = query["_id"]
        if key not in self.docs:
            assert upsert, "save_field_report must upsert"
            self.docs[key] = dict(update.get("$setOnInsert", {}))
        self.docs[key].update(update.get("$set", {}))

    def find_many(self):  # pragma: no cover - convenience for debugging
        return list(self.docs.values())


def _payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "task_id": "noopunk-daily-collection",
        "report_date": "2026-12-08",
        "window_start": "2026-12-08T05:00:00+00:00",
        "window_end": "2026-12-08T07:00:00+00:00",
        "author": {"type": "agent", "reference": "ai-noopunk"},
        "studies": ["ai26", "fi27"],
        "trends": ["fi27 carried the overnight traffic"],
        "observations": [
            {
                "study": "ai26",
                "interpretation": "The X stratum stayed timestamped after the mapper fix.",
                "uncertainty": "One day is not a trend.",
            }
        ],
    }
    payload.update(overrides)
    return payload


def test_the_identity_is_derived_not_trusted() -> None:
    report = build_report(_payload())

    assert report.report_id == compute_report_id(
        task_id="noopunk-daily-collection",
        report_date=report.report_date,
        author_type="agent",
        studies=report.studies,
    )


def test_a_payload_that_claims_a_foreign_id_is_refused() -> None:
    """Otherwise a report could overwrite another day's document."""
    with pytest.raises(ValueError, match="does not match the report it claims"):
        build_report(_payload(report_id="0" * 32))


def test_an_identical_identity_may_be_supplied() -> None:
    derived = build_report(_payload()).report_id

    assert build_report(_payload(report_id=derived)).report_id == derived


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"author": {"reference": "ai-noopunk"}}, "author.type"),
        ({"author": {"type": "agent", "reference": ""}}, "reference"),
        ({"report_date": "8.12.2026"}, "ISO date"),
        ({"studies": "ai26"}, "studies must be a list"),
    ],
)
def test_incomplete_or_malformed_payloads_are_refused(overrides, message) -> None:
    with pytest.raises((ValueError, Exception)) as excinfo:
        build_report(_payload(**overrides))
    assert message in str(excinfo.value)


def test_emit_writes_then_reads_back_a_valid_document() -> None:
    collection = FakeCollection()

    result = emit(_payload(), collection)

    assert result["outcome"] == "inserted"
    assert result["validated"] is True
    assert result["observations"] == 1
    assert list(collection.docs) == [result["report_id"]]


def test_a_retry_updates_in_place_and_does_not_create_a_twin() -> None:
    collection = FakeCollection()

    first = emit(_payload(), collection)
    second = emit(_payload(delivery=[{"channel": "telegram", "status": "delivered"}]), collection)

    assert first["report_id"] == second["report_id"]
    assert second["outcome"] == "updated"
    assert len(collection.docs) == 1


def test_dry_run_validates_without_writing(tmp_path: Path, capsys) -> None:
    path = tmp_path / "report.json"
    path.write_text(json.dumps(_payload()), encoding="utf-8")

    code = main(["--input", str(path), "--dry-run", "--database", "laclaugpt"])

    out = json.loads(capsys.readouterr().out)
    assert code == 0
    assert out["written"] is False
    assert out["destination"] == "laclaugpt.laclaugpt_ai26_fi27_field_reports"
    assert len(out["report_id"]) == 32


def test_an_invalid_document_is_refused_before_any_connection(tmp_path: Path, capsys) -> None:
    path = tmp_path / "report.json"
    path.write_text(json.dumps(_payload(task_id="")), encoding="utf-8")

    code = main(["--input", str(path)])

    assert code == 2
    assert "task_id" in capsys.readouterr().err


def test_writing_without_a_configured_uri_refuses_rather_than_guessing(
    tmp_path: Path, capsys, monkeypatch
) -> None:
    monkeypatch.delenv("LACLAUGPT_MONGODB_URI", raising=False)
    path = tmp_path / "report.json"
    path.write_text(json.dumps(_payload()), encoding="utf-8")

    code = main(["--input", str(path)])

    assert code == 2
    assert "LACLAUGPT_MONGODB_URI is not set" in capsys.readouterr().err
