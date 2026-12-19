"""Issue #273 — expiry of the human-review backlog.

The clauses under test: expiry is disabled until configured; a dry run reports counts and changes
nothing; only held records past their own review window are selected, oldest first, in bounded
batches; approved, collected, promoted and leased records are never touched; an archive failure
prevents expiry; and expiry is recorded as expiry — never as a human rejection.
"""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from laclaugpt_data_collection.queue_expiry import (
    REASON,
    expire,
    plan_expiry,
)

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)


def _entry(
    key: str, *, status: str = "pending", held_days: int = 40, lease: str | None = None
) -> dict:
    return {
        "url_key": key,
        "status": status,
        "hold_since": NOW - timedelta(days=held_days),
        "lease_until": lease,
    }


class PlanTests(unittest.TestCase):
    def test_disabled_by_default(self) -> None:
        plan = plan_expiry([_entry("url:a")], now=NOW, ttl_days=0)
        self.assertEqual(plan.count, 0)
        self.assertEqual(plan.skipped, ())

    def test_held_record_past_its_window_is_selected(self) -> None:
        plan = plan_expiry([_entry("url:a", held_days=40)], now=NOW, ttl_days=30)
        self.assertEqual(plan.count, 1)
        self.assertEqual(plan.candidates[0]["url_key"], "url:a")

    def test_record_inside_the_window_is_skipped(self) -> None:
        plan = plan_expiry([_entry("url:a", held_days=10)], now=NOW, ttl_days=30)
        self.assertEqual(plan.count, 0)
        self.assertEqual(plan.reasons().get("within_ttl"), 1)

    def test_approved_collected_and_promoted_are_protected(self) -> None:
        entries = [
            _entry("url:a", status="approved"),
            _entry("url:b", status="not_approved"),
            _entry("url:c", status="promoted"),
            _entry("url:d", status="expired"),
        ]
        plan = plan_expiry(entries, now=NOW, ttl_days=30)
        self.assertEqual(plan.count, 0)
        for reason, count in plan.reasons().items():
            self.assertTrue(reason.startswith("protected_status:"), msg=reason)
            self.assertEqual(count, 1)

    def test_leased_record_is_not_expired_under_a_worker(self) -> None:
        lease = (NOW + timedelta(minutes=10)).isoformat()
        plan = plan_expiry([_entry("url:a", lease=lease)], now=NOW, ttl_days=30)
        self.assertEqual(plan.count, 0)
        self.assertEqual(plan.reasons().get("lease_active"), 1)

    def test_expired_lease_does_not_protect_the_record(self) -> None:
        lease = (NOW - timedelta(minutes=10)).isoformat()
        plan = plan_expiry([_entry("url:a", lease=lease)], now=NOW, ttl_days=30)
        self.assertEqual(plan.count, 1)

    def test_oldest_first_and_bounded(self) -> None:
        entries = [
            _entry("url:new", held_days=31),
            _entry("url:old", held_days=90),
            _entry("url:mid", held_days=45),
        ]
        plan = plan_expiry(entries, now=NOW, ttl_days=30, batch_size=2)
        self.assertEqual([entry["url_key"] for entry in plan.candidates], ["url:old", "url:mid"])

    def test_missing_hold_timestamp_is_skipped_not_guessed(self) -> None:
        entry = {"url_key": "url:a", "status": "pending"}
        plan = plan_expiry([entry], now=NOW, ttl_days=30)
        self.assertEqual(plan.count, 0)
        self.assertEqual(plan.reasons().get("hold_since_unknown"), 1)


class ExpireTests(unittest.TestCase):
    class FixtureArchive:
        def write(self, event, *, now):
            return event

    def _run(
        self, entries, *, ttl_days=30, batch_size=100, archive=FixtureArchive(), dry_run=False
    ):
        plan = plan_expiry(entries, now=NOW, ttl_days=ttl_days, batch_size=batch_size)
        marks: dict[str, dict] = {}
        result = expire(
            plan,
            now=NOW,
            archive=archive,
            mark_expired=lambda key, patch: marks.setdefault(key, patch),
            dry_run=dry_run,
        )
        return result, marks

    def test_dry_run_reports_and_changes_nothing(self) -> None:
        result, marks = self._run([_entry("url:a", held_days=40)], dry_run=True)
        self.assertTrue(result.dry_run)
        self.assertEqual(result.count, 0)
        self.assertEqual(marks, {})

    def test_expiry_marks_expired_with_its_own_reason(self) -> None:
        result, marks = self._run([_entry("url:a", held_days=40)])
        self.assertEqual(result.expired, ("url:a",))
        self.assertEqual(marks["url:a"]["status"], "expired")
        self.assertEqual(marks["url:a"]["reason"], REASON)
        self.assertNotEqual(marks["url:a"]["status"], "not_approved")

    def test_missing_archive_prevents_expiry(self) -> None:
        result, marks = self._run([_entry("url:a", held_days=40)], archive=None)
        self.assertEqual(result.expired, ())
        self.assertEqual(result.failed, (("url:a", "archive_required"),))
        self.assertEqual(marks, {})

    def test_first_discovery_is_not_a_hold_timestamp(self) -> None:
        record = {
            "url_key": "url:a",
            "status": "pending",
            "first_seen_at": NOW - timedelta(days=40),
        }
        self.assertEqual(plan_expiry([record], now=NOW, ttl_days=30).count, 0)

    def test_archive_failure_prevents_expiry(self) -> None:
        class Broken:
            def write(self, event, *, now):  # noqa: ANN001
                raise OSError("read-only file system")

        result, marks = self._run([_entry("url:a", held_days=40)], archive=Broken())
        self.assertEqual(result.count, 0)
        self.assertEqual(marks, {})
        self.assertTrue(any(reason.startswith("archive_error") for _, reason in result.failed))

    def test_archived_expiry_writes_a_snapshot_first(self) -> None:
        class RecordingArchive:
            def __init__(self, root: Path) -> None:
                self.root = root
                self.events: list[dict] = []

            def write(self, event: dict, *, now: datetime) -> Path:
                self.events.append(event)
                target = self.root / "expired.json"
                target.write_text("{}", encoding="utf-8")
                return target

        with tempfile.TemporaryDirectory() as tmp:
            archive = RecordingArchive(Path(tmp))
            result, marks = self._run([_entry("url:a", held_days=40)], archive=archive)
            self.assertEqual(result.expired, ("url:a",))
            self.assertEqual(len(archive.events), 1)
            self.assertEqual(archive.events[0]["reason"], REASON)
            self.assertTrue((Path(tmp) / "expired.json").exists())
            self.assertIn("url:a", marks)

    def test_batch_limit_is_honoured(self) -> None:
        entries = [_entry(f"url:{index}", held_days=40 + index) for index in range(10)]
        result, marks = self._run(entries, batch_size=3)
        self.assertEqual(result.count, 3)
        self.assertEqual(len(marks), 3)

    def test_second_run_selects_nothing_already_expired(self) -> None:
        entries = [_entry("url:a", held_days=40)]
        _, marks = self._run(entries)
        self.assertEqual(marks["url:a"]["status"], "expired")
        entries[0]["status"] = "expired"
        again, marks_again = self._run(entries)
        self.assertEqual(again.count, 0)
        self.assertEqual(marks_again, {})


if __name__ == "__main__":
    unittest.main()
