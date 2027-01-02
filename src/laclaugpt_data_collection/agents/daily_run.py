"""Idempotent daily run for the AI26 Cyborg Anthropologist (issue #519).

The issue is explicit about what a scheduled run must guarantee:

* a bounded daily run writes a versioned field report **even if nothing new was found**;
* a retry keeps the original window and idempotency key — no duplicate reports, no duplicate source
  registrations;
* when no capacity is available the task is **deferred**, persisted, and retried later, never faked.

This module is that bookkeeping and nothing else. It does not call a model, does not fetch, and does
not decide what to collect: it takes the role's steps as callables, runs them once per (project, window),
records exactly what happened, and refuses to run the same window twice.

The durable record is deliberately boring — a task document with the window, the attempt count, the
outcome of each step and a `next_attempt_at` when it is deferred — because an operator has to be able to
answer "did today's run happen, and if not, why" without reading agent transcripts.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
from collections.abc import Callable, Mapping, Sequence

DAILY_RUN_VERSION = "1.0.0"
#: How long to wait before retrying a deferred run, per the issue's fallback policy.
DEFER_HOURS = 1

STATUS_RUNNING = "running"
STATUS_DONE = "done"
STATUS_DEFERRED = "deferred"
STATUS_FAILED = "failed"


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True, slots=True)
class DailyWindow:
    """The window a daily run covers: the previous 24 hours, ending at `end`."""

    end: datetime
    days: int = 1

    @property
    def start(self) -> datetime:
        return self.end - timedelta(days=self.days)

    def idempotency_key(self, project_id: str) -> str:
        """Stable across retries: the same window must never produce two reports."""
        stamp = self.end.astimezone(timezone.utc).strftime("%Y-%m-%dT%H")
        return f"daily:{project_id}:{self.days}d:{stamp}"

    def task_id(self, project_id: str) -> str:
        digest = hashlib.sha256(self.idempotency_key(project_id).encode("utf-8")).hexdigest()[:16]
        return f"agent-task:{project_id}:{digest}"


@dataclass(slots=True)
class DailyRunResult:
    task_id: str
    idempotency_key: str
    status: str
    window_start: str
    window_end: str
    attempts: int = 0
    report_id: str = ""
    ingested: list[dict[str, Any]] = field(default_factory=list)
    registrations: list[dict[str, Any]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    next_attempt_at: str = ""
    reused: bool = False

    def to_document(self) -> dict[str, Any]:
        return {
            "id": self.task_id,
            "schema_version": DAILY_RUN_VERSION,
            "kind": "agent_daily_run",
            "idempotency_key": self.idempotency_key,
            "status": self.status,
            "window_start": self.window_start,
            "window_end": self.window_end,
            "attempts": self.attempts,
            "report_id": self.report_id,
            "ingested": self.ingested,
            "registrations": self.registrations,
            "errors": self.errors,
            "next_attempt_at": self.next_attempt_at,
            # True when this window had already been written: the caller is looking at the original
            # result, not at a second run of the same day.
            "reused": self.reused,
        }


def run_daily(
    *,
    project_id: str,
    window: DailyWindow,
    tasks: Any,
    discover: Callable[[DailyWindow], list[dict[str, Any]]],
    submit: Callable[[list[dict[str, Any]]], list[dict[str, Any]]],
    register: Callable[[list[dict[str, Any]]], list[dict[str, Any]]],
    report: Callable[[Mapping[str, Any]], str],
    apply: bool = False,
    now: datetime | None = None,
    capacity_available: bool = True,
) -> DailyRunResult:
    """Run one bounded daily pass, or report why it did not happen.

    `tasks` is a Mongo collection (or any object with `find_one`/`replace_one`). Every step result is
    recorded; a failure in one step does not discard the work of the others, and the report still gets
    written — a day when ingestion failed is a finding, not an empty day.
    """
    moment = now or _now()
    key = window.idempotency_key(project_id)
    task_id = window.task_id(project_id)

    existing = tasks.find_one({"idempotency_key": key}, {"_id": 0}) if apply else None
    if existing and existing.get("status") == STATUS_DONE:
        # The window is already written. A retry must return that result, not produce a second report.
        return DailyRunResult(
            task_id=str(existing.get("id") or task_id),
            idempotency_key=key,
            status=STATUS_DONE,
            window_start=str(existing.get("window_start") or window.start.isoformat()),
            window_end=str(existing.get("window_end") or window.end.isoformat()),
            attempts=int(existing.get("attempts") or 0),
            report_id=str(existing.get("report_id") or ""),
            ingested=list(existing.get("ingested") or []),
            registrations=list(existing.get("registrations") or []),
            errors=list(existing.get("errors") or []),
            reused=True,
        )
    attempts = int((existing or {}).get("attempts") or 0) + 1

    result = DailyRunResult(
        task_id=task_id,
        idempotency_key=key,
        status=STATUS_RUNNING,
        window_start=window.start.isoformat(timespec="seconds"),
        window_end=window.end.isoformat(timespec="seconds"),
        attempts=attempts,
    )

    if not capacity_available:
        result.status = STATUS_DEFERRED
        result.next_attempt_at = (moment + timedelta(hours=DEFER_HOURS)).isoformat(
            timespec="seconds"
        )
        result.errors.append("no eligible agent capacity; the run is deferred, not skipped")
        _persist(tasks, result, apply)
        return result

    candidates: list[dict[str, Any]] = []
    try:
        candidates = discover(window) or []
        result.ingested = submit(candidates) if candidates else []
    except Exception as exc:  # noqa: BLE001 - a failed step is recorded, not fatal to the report
        result.errors.append(f"discovery_or_submit: {type(exc).__name__}: {exc}"[:400])

    try:
        result.registrations = register(candidates) if candidates else []
    except Exception as exc:  # noqa: BLE001
        result.errors.append(f"register: {type(exc).__name__}: {exc}"[:400])

    notes = {
        "project_id": project_id,
        "window_start": result.window_start,
        "window_end": result.window_end,
        "candidates": candidates,
        "ingested": result.ingested,
        "registrations": result.registrations,
        "errors": result.errors,
    }
    try:
        result.report_id = report(notes)
    except Exception as exc:  # noqa: BLE001
        result.errors.append(f"report: {type(exc).__name__}: {exc}"[:400])
        result.status = STATUS_FAILED
        _persist(tasks, result, apply)
        return result

    # Report written means the window is satisfied; per-step errors stay visible in the document.
    result.status = STATUS_DONE
    _persist(tasks, result, apply)
    return result


def _persist(tasks: Any, result: DailyRunResult, apply: bool) -> None:
    if not apply:
        return
    tasks.replace_one({"id": result.task_id}, result.to_document(), upsert=True)


def should_retry(existing: Mapping[str, Any], *, now: datetime | None = None) -> bool:
    """Is a deferred or failed task due? Done tasks are never retried."""
    status = str(existing.get("status") or "")
    if status == STATUS_DONE:
        return False
    if status not in {STATUS_DEFERRED, STATUS_FAILED, STATUS_RUNNING}:
        return True
    due = existing.get("next_attempt_at")
    if not due:
        # A failed run without a schedule is due immediately: somebody asked for it.
        return status == STATUS_FAILED
    try:
        return _parse(str(due)) <= (now or _now())
    except ValueError:
        return True


def _parse(value: str) -> datetime:
    moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def summarise_runs(documents: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """Counting the outcomes, for the operator's view of the scheduler."""
    counts = {STATUS_DONE: 0, STATUS_DEFERRED: 0, STATUS_FAILED: 0, STATUS_RUNNING: 0}
    for document in documents:
        status = str(document.get("status") or "")
        if status in counts:
            counts[status] += 1
    counts["total"] = len(documents)
    return counts


def dumps(result: DailyRunResult) -> str:
    return json.dumps(result.to_document(), indent=2, ensure_ascii=False)
