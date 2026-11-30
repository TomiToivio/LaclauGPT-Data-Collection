"""Dates that were stored as "missing", and handoffs that deny their own record (#508).

Two separate defects, one theme: the corpus withheld evidence it already had.

* `parse_source_time` accepted day-first (`14 October 2026`) but not month-first (`October 14, 2026`),
  nor an epoch integer, so 22 stored records were treated as undated although they carried a date.
* `handoff` is derived once at ingestion. Where a date arrived later, the stored handoff kept saying
  `missing_source_publication_time` — 55 records, three of them dated inside the study window, i.e.
  collected evidence the analysis could not see.

The parser tests are format tests; the reconciliation tests prove the repair only touches the derived
field and keeps what it replaced.
"""

from __future__ import annotations

import importlib.util
from datetime import UTC, datetime
from pathlib import Path

import pytest

from laclaugpt_data_collection.realtime import parse_source_time

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "reconcile_ai26_handoff_drift", ROOT / "scripts" / "reconcile_ai26_handoff_drift.py"
)
assert _spec and _spec.loader
drift = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(drift)

FLOOR = datetime(2026, 9, 1, tzinfo=UTC)


class TestMonthFirstDates:
    def test_a_us_month_first_stamp_is_read(self) -> None:
        assert parse_source_time("October 14, 2026") == datetime(2026, 10, 14, tzinfo=UTC)

    def test_the_abbreviated_month_is_read_too(self) -> None:
        assert parse_source_time("Nov 12, 2026") == datetime(2026, 11, 12, tzinfo=UTC)

    def test_the_day_first_form_still_works(self) -> None:
        """The two spellings must not shadow each other."""
        assert parse_source_time("14 October 2026") == datetime(2026, 10, 14, tzinfo=UTC)

    def test_a_month_first_stamp_inside_the_window_is_eligible_shaped(self) -> None:
        parsed = parse_source_time("October 14, 2026")
        assert parsed is not None and parsed >= FLOOR


class TestEpochIntegers:
    def test_milliseconds_from_an_api_are_read(self) -> None:
        assert parse_source_time("1768799669000") == datetime(2026, 1, 19, 5, 14, 29, tzinfo=UTC)

    def test_seconds_are_read(self) -> None:
        assert parse_source_time("1768799669") == datetime(2026, 1, 19, 5, 14, 29, tzinfo=UTC)

    def test_a_bare_year_is_not_a_timestamp(self) -> None:
        """`2026` is a year, not an epoch, and must not become 1970-01-01."""
        assert parse_source_time("2026") is None

    def test_a_numeric_id_is_not_a_timestamp(self) -> None:
        assert parse_source_time("12345") is None


class TestRefusalsAreStillRefusals:
    def test_garbage_is_refused_rather_than_guessed(self) -> None:
        """The corrupt `],` values found in the store must not be coerced into a date."""
        assert parse_source_time("],") is None
        assert parse_source_time("") is None
        assert parse_source_time(None) is None

    def test_iso_still_wins(self) -> None:
        assert parse_source_time("2026-08-27T00:00:00+00:00") == datetime(2026, 8, 27, tzinfo=UTC)


def _record(**overrides):
    document = {
        "_id": "abc123",
        "project_id": "ai26",
        "source_url": "https://example.invalid/a",
        "handoff": {
            "status": "excluded",
            "reason": "missing_source_publication_time",
            "published_at": None,
        },
        "source": {
            "platform": "web",
            "created_at": "2026-10-14T00:00:00+00:00",
            "collected_at": "2026-11-30T05:00:00+00:00",
            "raw_metadata": {},
        },
        "content": {"text": "x" * 400, "language": "en"},
    }
    document.update(overrides)
    return document


class TestTheDriftIsVisible:
    def test_a_dated_record_labelled_undated_is_a_change(self) -> None:
        decision = drift.decide(_record())

        assert decision["changed"] is True
        assert decision["fresh"]["status"] == "ready"
        assert decision["fresh"]["published_at"] == "2026-10-14T00:00:00+00:00"

    def test_a_date_before_the_floor_becomes_the_truthful_reason(self) -> None:
        decision = drift.decide(
            _record(
                source={
                    "platform": "web",
                    "created_at": "2026-01-07T00:00:00+00:00",
                    "collected_at": "2026-11-30T05:00:00+00:00",
                }
            )
        )

        assert decision["fresh"]["reason"] == "before_publication_date_floor"
        assert decision["fresh"]["status"] == "excluded"

    def test_a_record_with_no_date_is_untouched(self) -> None:
        """Nothing to reconcile: the stored reason is already the truth."""
        decision = drift.decide(_record(source={"platform": "web", "created_at": None}))

        assert decision["changed"] is False
        assert decision["fresh"]["reason"] == "missing_source_publication_time"


class _Collection:
    def __init__(self) -> None:
        self.writes: list[tuple[dict, dict]] = []

    def update_one(self, query: dict, update: dict) -> None:
        self.writes.append((query, update))


class TestTheRepairKeepsWhatItReplaced:
    def test_only_the_handoff_is_written_and_the_old_value_is_kept(self) -> None:
        document = _record()
        decision = drift.decide(document)
        collection = _Collection()

        drift.apply_one(collection, document, decision, "2026-11-30T18:00:00+00:00")

        ((query, update),) = collection.writes
        assert query == {"_id": "abc123"}
        assert set(update["$set"]) == {
            "handoff",
            "source.raw_metadata.handoff_drift_previous",
        }
        previous = update["$set"]["source.raw_metadata.handoff_drift_previous"]
        assert previous["reason"] == "missing_source_publication_time"
        assert previous["source_created_at"] == "2026-10-14T00:00:00+00:00"
        # The date itself is never rewritten by a repair that only recomputes a derived field.
        assert "source" not in update["$set"]


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
