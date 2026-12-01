#!/usr/bin/env python3
"""Report whether AI26 hourly collection is actually running (#552).

The incident this tool exists for: the collection stage failed closed on twelve consecutive hourly
cycles — 2026-11-30 18:10 to 2026-12-01 06:01 — and nothing noticed. Every tick wrote the same three
lines to `data/logs/ai26-laskin-collect.log` and exited `runner_status=2`. The guard behaved exactly as
designed; the *detection* was the gap, and finding it took a human reading the log by hand.

Two conditions are checked, because either alone can mean a dead stage:

* **consecutive failures** — a stage that keeps failing is dead even if `cron` is firing;
* **staleness** — the newest *successful* end marker is older than a threshold, which catches a stage
  that stopped being scheduled at all (no failures to count, just silence).

Both are visible in the log's own grammar: a clean cycle ends with
`[ts] AI26 Laskin collection end`, a failed one with `... end runner_status=N (...)`. Absence of the
marker is treated as silence, not as success — an unreadable or missing log is an alert, never a pass.

Exit codes match the rest of the tooling: `0` healthy, `2` alert. The JSON is meant to be consumed by a
timer or a daily health reader; the text form is for a human running it by hand.

Usage::

    python scripts/audit_ai26_collection_health.py
    python scripts/audit_ai26_collection_health.py --json
    python scripts/audit_ai26_collection_health.py --now 2026-12-01T05:30:00+02:00   # replay an incident
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

DEFAULT_LOG = Path("data/logs/ai26-laskin-collect.log")
DEFAULT_MAX_AGE_HOURS = 2.5
DEFAULT_MAX_CONSECUTIVE_FAILURES = 2

#: `[2026-12-01T05:10:03+02:00] AI26 Laskin collection end runner_status=2 (...)`
_END = re.compile(
    r"^\[(?P<ts>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2}))\]\s*"
    r"AI26 Laskin collection end(?:\s+runner_status=(?P<status>\d+))?"
)

#: What the wrapper logs when the guard stops a cycle. The detail after the colon is the
#: guard's own blocking reason (#552), which is what an operator actually needs.
_FAILURE = re.compile(
    r"^\[(?P<ts>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2}))\]\s*"
    r"AI26(?: Laskin collection)? runtime verification failed(?: closed)?[;:]?\s*(?P<detail>.*)$"
)

#: A cycle that died before reaching its end marker is still a failed cycle.
_START = re.compile(
    r"^\[(?P<ts>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2}))\]\s*"
    r"AI26 Laskin collection start"
)


def parse_timestamp(value: str) -> datetime:
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    if re.search(r"[+-]\d{2}\d{2}$", text):  # +0200 without a colon
        text = text[:-2] + ":" + text[-2:]
    return datetime.fromisoformat(text).astimezone(UTC)


def read_cycles(lines: list[str], *, until: datetime | None = None) -> list[dict[str, Any]]:
    """Every finished cycle, in log order: timestamp, status (0 when the marker has none).

    ``until`` drops cycles that happened after the assessed instant, so ``--now`` replays a past
    window instead of reading the future part of the log (a replay at 00:30 must not see 04:10).
    """
    cycles: list[dict[str, Any]] = []
    for line in lines:
        match = _END.match(line.strip())
        if not match:
            continue
        at = parse_timestamp(match.group("ts"))
        if until is not None and at > until:
            continue
        cycles.append({"at": at, "status": int(match.group("status") or 0)})
    return cycles


def last_failure_detail(lines: list[str]) -> str:
    """The newest failure line's own words, so an alert says *why* the stage stopped."""
    for line in reversed(lines):
        match = _FAILURE.match(line.strip())
        if match:
            detail = match.group("detail").strip()
            # The wrapper's own trailer is not a reason; older log lines carry only that.
            detail = detail.split("; collection stopped")[0]
            detail = detail.replace("collection stopped", "").strip(" ;:—-")
            return detail
    return ""


def trailing_start_without_end(lines: list[str], *, until: datetime | None = None) -> bool:
    """True when the newest marker is a `start` — the running cycle, or a killed one."""
    last_start = last_end = -1
    for index, line in enumerate(lines):
        stripped = line.strip()
        match = _START.match(stripped) or _END.match(stripped)
        if match and until is not None and parse_timestamp(match.group("ts")) > until:
            continue
        if _START.match(stripped):
            last_start = index
        elif _END.match(stripped):
            last_end = index
    return last_start > last_end


def assess(
    lines: list[str],
    *,
    now: datetime,
    max_age_hours: float = DEFAULT_MAX_AGE_HOURS,
    max_consecutive_failures: int = DEFAULT_MAX_CONSECUTIVE_FAILURES,
) -> dict[str, Any]:
    """The verdict, without any I/O. Kept pure so the incident logs can be replayed in tests."""
    cycles = read_cycles(lines, until=now)
    reasons: list[str] = []
    if not cycles:
        return {
            "status": "alert",
            "reasons": ["no completed collection cycle found in the log"],
            "cycles": 0,
            "consecutive_failures": 0,
            "last_success_at": None,
            "age_hours": None,
            "max_age_hours": max_age_hours,
            "max_consecutive_failures": max_consecutive_failures,
            "last_failure_detail": "",
        }

    last_success = next((c for c in reversed(cycles) if c["status"] == 0), None)
    consecutive = 0
    for cycle in reversed(cycles):
        if cycle["status"] == 0:
            break
        consecutive += 1

    age_hours = None
    if last_success is not None:
        age_hours = round((now - last_success["at"]).total_seconds() / 3600, 2)
        if age_hours > max_age_hours:
            reasons.append(
                f"newest successful cycle is {age_hours} h old (limit {max_age_hours} h)"
            )
    else:
        reasons.append("no successful cycle has ever completed")

    detail = last_failure_detail(lines)
    if consecutive >= max_consecutive_failures:
        suffix = f": {detail}" if detail else ""
        reasons.append(
            f"{consecutive} consecutive failed cycles (limit {max_consecutive_failures}){suffix}"
        )

    if trailing_start_without_end(lines, until=now) and age_hours is not None and age_hours <= max_age_hours:
        # A cycle in progress is normal; mention it without alerting on it.
        reasons_note = "a cycle started and has not ended yet"
    else:
        reasons_note = ""

    return {
        "status": "alert" if reasons else "ok",
        "reasons": reasons,
        "note": reasons_note,
        "cycles": len(cycles),
        "consecutive_failures": consecutive,
        "last_success_at": last_success["at"].isoformat() if last_success else None,
        "last_cycle_status": cycles[-1]["status"],
        "last_failure_detail": detail,
        "age_hours": age_hours,
        "max_age_hours": max_age_hours,
        "max_consecutive_failures": max_consecutive_failures,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", type=Path, default=DEFAULT_LOG)
    parser.add_argument("--max-age-hours", type=float, default=DEFAULT_MAX_AGE_HOURS)
    parser.add_argument(
        "--max-consecutive-failures", type=int, default=DEFAULT_MAX_CONSECUTIVE_FAILURES
    )
    parser.add_argument("--now", help="ISO timestamp to assess against; defaults to the wall clock")
    parser.add_argument("--tail", type=int, default=20000, help="how many log lines to read")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    now = parse_timestamp(args.now) if args.now else datetime.now(UTC)
    if not args.log.is_file():
        verdict: dict[str, Any] = {
            "status": "alert",
            "reasons": [f"collection log not found: {args.log}"],
            "checked_at": now.isoformat(),
        }
    else:
        with args.log.open("r", encoding="utf-8", errors="replace") as handle:
            lines = handle.readlines()[-args.tail :]
        verdict = assess(
            lines,
            now=now,
            max_age_hours=args.max_age_hours,
            max_consecutive_failures=args.max_consecutive_failures,
        )
        verdict["checked_at"] = now.isoformat()
        verdict["log"] = str(args.log)

    if args.json:
        print(json.dumps(verdict, indent=2, ensure_ascii=False))
    else:
        if verdict["status"] == "ok":
            print(
                f"AI26 collection healthy: last success {verdict.get('last_success_at')} "
                f"({verdict.get('age_hours')} h ago), {verdict.get('consecutive_failures')} consecutive failures"
            )
        else:
            print("AI26 collection ALERT")
            for reason in verdict["reasons"]:
                print(f"  - {reason}")
    return 0 if verdict["status"] == "ok" else 2


if __name__ == "__main__":
    raise SystemExit(main())
