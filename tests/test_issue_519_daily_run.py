"""The daily run must be idempotent, deferrable, and honest about what it did (issue #519).

No network, no Mongo: the task store is a dict-backed fake, and the steps are callables that count
what they were asked to do. What is under test is the bookkeeping the issue demands — one report per
window, a deferred run that is retried rather than faked, and per-step errors that survive into the
report instead of vanishing.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from laclaugpt_data_collection.agents.daily_run import (
    STATUS_DEFERRED,
    STATUS_DONE,
    STATUS_FAILED,
    DailyWindow,
    run_daily,
    should_retry,
    summarise_runs,
)

NOW = datetime(2026, 11, 30, 6, 0, tzinfo=timezone.utc)


class FakeTasks:
    """The smallest thing that behaves like the Mongo collection the real call uses."""

    def __init__(self) -> None:
        self.docs: dict[str, dict[str, Any]] = {}

    def find_one(self, query: dict[str, Any], projection: dict[str, Any] | None = None):
        for doc in self.docs.values():
            if all(doc.get(key) == value for key, value in query.items()):
                return dict(doc)
        return None

    def replace_one(self, query: dict[str, Any], document: dict[str, Any], upsert: bool = False):
        self.docs[document["id"]] = dict(document)
        return type("Result", (), {"upserted_id": document["id"], "modified_count": 1})()


def steps(
    *,
    candidates: list[dict[str, Any]] | None = None,
    ingest_status: str = "inserted",
    register_status: str = "registered",
    fail_discover: bool = False,
    fail_report: bool = False,
):
    calls = {"discover": 0, "submit": 0, "register": 0, "report": 0}
    found = (
        candidates
        if candidates is not None
        else [{"url": "https://example.invalid/a", "arena": "elites"}]
    )

    def discover(window: DailyWindow):
        calls["discover"] += 1
        if fail_discover:
            raise RuntimeError("feed sweep failed")
        return found

    def submit(items):
        calls["submit"] += 1
        return [{"url": item["url"], "status": ingest_status} for item in items]

    def register(items):
        calls["register"] += 1
        return [
            {"kind": "feed", "identity": "https://example.invalid/feed", "status": register_status}
        ]

    def report(notes):
        calls["report"] += 1
        if fail_report:
            raise RuntimeError("report store unavailable")
        return f"field-report:ai26:{notes['window_end'][:10]}:test"

    return calls, discover, submit, register, report


def test_one_window_produces_exactly_one_report() -> None:
    tasks = FakeTasks()
    calls, discover, submit, register, report = steps()
    window = DailyWindow(end=NOW)

    first = run_daily(
        project_id="ai26",
        window=window,
        tasks=tasks,
        discover=discover,
        submit=submit,
        register=register,
        report=report,
        apply=True,
        now=NOW,
    )
    second = run_daily(
        project_id="ai26",
        window=window,
        tasks=tasks,
        discover=discover,
        submit=submit,
        register=register,
        report=report,
        apply=True,
        now=NOW + timedelta(minutes=5),
    )

    assert first.status == STATUS_DONE
    assert second.status == STATUS_DONE
    assert second.reused is True
    assert second.report_id == first.report_id
    # The steps ran once: a retry of the same window must not re-ingest or re-register anything.
    assert calls["report"] == 1
    assert calls["submit"] == 1
    assert len(tasks.docs) == 1


def test_a_quiet_day_still_writes_a_report() -> None:
    tasks = FakeTasks()
    calls, discover, submit, register, report = steps(candidates=[])

    result = run_daily(
        project_id="ai26",
        window=DailyWindow(end=NOW),
        tasks=tasks,
        discover=discover,
        submit=submit,
        register=register,
        report=report,
        apply=True,
        now=NOW,
    )

    assert result.status == STATUS_DONE
    assert result.ingested == []
    assert result.report_id.startswith("field-report:")
    assert calls["report"] == 1


def test_no_capacity_defers_the_run_instead_of_skipping_it() -> None:
    tasks = FakeTasks()
    calls, discover, submit, register, report = steps()

    result = run_daily(
        project_id="ai26",
        window=DailyWindow(end=NOW),
        tasks=tasks,
        discover=discover,
        submit=submit,
        register=register,
        report=report,
        apply=True,
        now=NOW,
        capacity_available=False,
    )

    assert result.status == STATUS_DEFERRED
    assert result.report_id == ""
    assert result.next_attempt_at
    assert calls["discover"] == 0 and calls["report"] == 0
    stored = tasks.docs[result.task_id]
    assert stored["status"] == STATUS_DEFERRED
    # The window is preserved on the stored task, so the retry covers the original day.
    assert stored["window_end"] == result.window_end


def test_a_deferred_run_is_due_after_the_defer_interval() -> None:
    tasks = FakeTasks()
    calls, discover, submit, register, report = steps()
    result = run_daily(
        project_id="ai26",
        window=DailyWindow(end=NOW),
        tasks=tasks,
        discover=discover,
        submit=submit,
        register=register,
        report=report,
        apply=True,
        now=NOW,
        capacity_available=False,
    )
    stored = tasks.docs[result.task_id]

    assert should_retry(stored, now=NOW + timedelta(minutes=30)) is False
    assert should_retry(stored, now=NOW + timedelta(hours=1, minutes=1)) is True


def test_a_done_run_is_never_retried() -> None:
    tasks = FakeTasks()
    calls, discover, submit, register, report = steps()
    result = run_daily(
        project_id="ai26",
        window=DailyWindow(end=NOW),
        tasks=tasks,
        discover=discover,
        submit=submit,
        register=register,
        report=report,
        apply=True,
        now=NOW,
    )

    assert should_retry(tasks.docs[result.task_id], now=NOW + timedelta(days=3)) is False


def test_a_failed_discovery_does_not_lose_the_report() -> None:
    tasks = FakeTasks()
    calls, discover, submit, register, report = steps(fail_discover=True)

    result = run_daily(
        project_id="ai26",
        window=DailyWindow(end=NOW),
        tasks=tasks,
        discover=discover,
        submit=submit,
        register=register,
        report=report,
        apply=True,
        now=NOW,
    )

    assert result.status == STATUS_DONE
    assert any("discovery_or_submit" in error for error in result.errors)
    assert result.report_id  # the day is reported even though the sweep failed


def test_a_failed_report_marks_the_run_failed_and_retryable() -> None:
    tasks = FakeTasks()
    calls, discover, submit, register, report = steps(fail_report=True)

    result = run_daily(
        project_id="ai26",
        window=DailyWindow(end=NOW),
        tasks=tasks,
        discover=discover,
        submit=submit,
        register=register,
        report=report,
        apply=True,
        now=NOW,
    )

    assert result.status == STATUS_FAILED
    assert any("report:" in error for error in result.errors)
    assert should_retry(tasks.docs[result.task_id], now=NOW + timedelta(minutes=1)) is True


def test_the_idempotency_key_is_stable_and_window_specific() -> None:
    one = DailyWindow(end=NOW).idempotency_key("ai26")
    two = DailyWindow(end=NOW).idempotency_key("ai26")
    later = DailyWindow(end=NOW + timedelta(days=1)).idempotency_key("ai26")

    assert one == two
    assert one != later
    assert one.startswith("daily:ai26:1d:")


def test_a_dry_run_writes_nothing() -> None:
    tasks = FakeTasks()
    calls, discover, submit, register, report = steps()

    result = run_daily(
        project_id="ai26",
        window=DailyWindow(end=NOW),
        tasks=tasks,
        discover=discover,
        submit=submit,
        register=register,
        report=report,
        apply=False,
        now=NOW,
    )

    assert result.status == STATUS_DONE
    assert tasks.docs == {}


def test_the_operator_summary_counts_outcomes() -> None:
    summary = summarise_runs(
        [
            {"status": STATUS_DONE},
            {"status": STATUS_DONE},
            {"status": STATUS_DEFERRED},
            {"status": STATUS_FAILED},
            {"status": "running"},
        ]
    )
    assert summary["done"] == 2
    assert summary["deferred"] == 1
    assert summary["failed"] == 1
    assert summary["total"] == 5
