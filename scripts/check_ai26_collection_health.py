#!/usr/bin/env python3
"""Consecutive-failure and staleness check for the AI26 Laskin collection stage.

The hourly wrapper already emits a terminal marker for every tick. A failed tick
is visible only by reading the log, which is how #552 lost twelve consecutive
cycles without an alert. This helper keeps a small local state file and turns
that pattern into an explicit signal:

* ``--record`` is called by the wrapper after every tick. A non-zero runner
  status increments ``consecutive_failures``; a clean tick resets it and records
  ``last_success_at``.
* ``--check`` is for the daily maintenance reader. It exits 2 when there have
  been at least ``--threshold`` consecutive failures or when the last successful
  tick is older than ``--stale-hours``.

The state file is runtime data under ``data/status/`` and is never committed.
Exit codes for ``--check``: 0 healthy, 2 alert, 1 the check could not be made.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

DEFAULT_THRESHOLD = 2
DEFAULT_STALE_HOURS = 2.5
STATE_VERSION = 1


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_time(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def load_state(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _write_state(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def record_tick(
    path: Path,
    status: int,
    *,
    now: datetime | None = None,
    threshold: int = DEFAULT_THRESHOLD,
) -> dict[str, Any]:
    """Record one terminal tick status and return the updated state."""
    moment = (now or _now()).astimezone(timezone.utc)
    previous = load_state(path)
    try:
        prior_failures = max(0, int(previous.get("consecutive_failures") or 0))
    except (TypeError, ValueError):
        prior_failures = 0

    if status == 0:
        consecutive = 0
        last_success = moment.isoformat()
    else:
        consecutive = prior_failures + 1
        last_success = previous.get("last_success_at")

    payload: dict[str, Any] = {
        "version": STATE_VERSION,
        "last_status": int(status),
        "consecutive_failures": consecutive,
        "threshold": int(threshold),
        "last_success_at": last_success,
        "last_finished_at": moment.isoformat(),
    }
    if consecutive >= threshold:
        payload["alert"] = True
        payload["alert_reason"] = (
            f"{consecutive} consecutive non-zero collection ticks "
            f"(threshold {threshold})"
        )
    _write_state(path, payload)
    return payload


def evaluate(
    path: Path,
    *,
    now: datetime | None = None,
    threshold: int = DEFAULT_THRESHOLD,
    stale_hours: float = DEFAULT_STALE_HOURS,
) -> dict[str, Any]:
    """Return a health verdict for the state file, without mutating it."""
    state = load_state(path)
    if not state:
        return {
            "ok": False,
            "reason": "no collection health state; the wrapper has not recorded a tick",
            "state_path": str(path),
        }

    moment = (now or _now()).astimezone(timezone.utc)
    try:
        failures = max(0, int(state.get("consecutive_failures") or 0))
    except (TypeError, ValueError):
        failures = 0
    last_success = _parse_time(state.get("last_success_at"))
    stale_after = timedelta(hours=stale_hours)
    stale = last_success is None or (moment - last_success) > stale_after

    reasons: list[str] = []
    if failures >= threshold:
        reasons.append(
            f"{failures} consecutive non-zero ticks (threshold {threshold})"
        )
    if stale:
        if last_success is None:
            reasons.append("no successful tick recorded")
        else:
            age_hours = (moment - last_success).total_seconds() / 3600
            reasons.append(
                f"last successful tick was {age_hours:.1f}h ago "
                f"(stale after {stale_hours:g}h)"
            )

    return {
        "ok": not reasons,
        "reason": "; ".join(reasons) if reasons else "healthy",
        "consecutive_failures": failures,
        "last_status": state.get("last_status"),
        "last_success_at": state.get("last_success_at"),
        "last_finished_at": state.get("last_finished_at"),
        "state_path": str(path),
    }


def _alert_line(verdict: dict[str, Any]) -> str:
    return (
        "AI26 COLLECTION ALERT: "
        f"{verdict['reason']}; state={verdict['state_path']}; "
        "inspect data/logs/ai26-laskin-collect.log and restore a clean, deployed checkout"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--record", action="store_true", help="record one tick")
    parser.add_argument("--check", action="store_true", help="check current health")
    parser.add_argument("--status", type=int, help="terminal tick status for --record")
    parser.add_argument("--threshold", type=int, default=DEFAULT_THRESHOLD)
    parser.add_argument("--stale-hours", type=float, default=DEFAULT_STALE_HOURS)
    parser.add_argument("--quiet", action="store_true", help="only print alerts on --record")
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    args = parser.parse_args(argv)

    if args.record == args.check:
        parser.error("choose exactly one of --record or --check")
    if args.record and args.status is None:
        parser.error("--record requires --status")

    if args.record:
        state = record_tick(
            args.state,
            int(args.status),
            threshold=max(1, args.threshold),
        )
        verdict = evaluate(
            args.state,
            threshold=max(1, args.threshold),
            stale_hours=args.stale_hours,
        )
        if args.json:
            print(json.dumps({"state": state, "verdict": verdict}, indent=2, sort_keys=True))
        elif not args.quiet:
            print(json.dumps(state, indent=2, sort_keys=True))
        if verdict.get("ok") is False and state.get("alert"):
            print(_alert_line(verdict), file=sys.stderr)
        return 0

    verdict = evaluate(
        args.state,
        threshold=max(1, args.threshold),
        stale_hours=args.stale_hours,
    )
    if args.json:
        print(json.dumps(verdict, indent=2, sort_keys=True))
    else:
        prefix = "ok" if verdict["ok"] else "FAIL"
        print(f"AI26 collection health: {prefix} ({verdict['reason']})")
        if not verdict["ok"]:
            print(_alert_line(verdict), file=sys.stderr)
    return 0 if verdict["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
