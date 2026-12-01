"""A fail-closed stage must not be able to fail silently for twelve hours (#552).

The incident: AI26 hourly collection exited `runner_status=2` on twelve consecutive cycles between
2026-11-30 18:10 and 2026-12-01 06:01, and the only reason anyone noticed was a human reading the log.
The guard was correct; nothing consumed its verdict.

These tests replay the incident's own log grammar rather than an idealised version of it, because the
detector is only useful if it reads what the wrapper actually writes:

    [ts] AI26 Laskin collection start
    [ts] AI26 Laskin collection end                       <- clean
    [ts] AI26 Laskin collection end runner_status=2 (...)  <- failed cycle

and silence — no marker at all — must be an alert, never a pass.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from scripts.audit_ai26_collection_health import (
    assess,
    last_failure_detail,
    parse_timestamp,
    trailing_start_without_end,
)

TZ = timezone(timedelta(hours=2))


def ts(dt: datetime) -> str:
    return dt.astimezone(TZ).isoformat(timespec="seconds")


def cycle(dt: datetime, status: int | None = None) -> list[str]:
    lines = [f"[{ts(dt)}] AI26 Laskin collection start"]
    if status is None:
        lines.append(f"[{ts(dt + timedelta(seconds=25))}] AI26 Laskin collection end")
    else:
        lines.append(
            f"[{ts(dt + timedelta(seconds=2))}] AI26 Laskin collection runtime verification failed closed; "
            "collection stopped"
        )
        lines.append(
            f"[{ts(dt + timedelta(seconds=2))}] AI26 Laskin collection end runner_status={status} "
            "(tick partial/interrupted; see status/errors above)"
        )
    return lines


START = datetime(2026, 11, 30, 17, 10, tzinfo=TZ)


def test_a_clean_hour_is_healthy():
    lines = cycle(START)
    verdict = assess(lines, now=START + timedelta(seconds=30))

    assert verdict["status"] == "ok"
    assert verdict["consecutive_failures"] == 0
    assert verdict["age_hours"] == pytest.approx(5 / 3600, abs=0.01)


def test_the_twelve_cycle_incident_is_detected():
    """The real sequence: one clean cycle, then twelve failures, assessed mid-outage."""
    lines = cycle(START)
    for hour in range(1, 13):
        lines += cycle(START + timedelta(hours=hour), status=2)

    verdict = assess(lines, now=START + timedelta(hours=12, minutes=20))

    assert verdict["status"] == "alert"
    assert verdict["consecutive_failures"] == 12
    assert any("12 consecutive failed cycles" in r for r in verdict["reasons"])
    assert any("newest successful cycle" in r for r in verdict["reasons"])


def test_one_failed_cycle_is_below_the_threshold():
    lines = cycle(START) + cycle(START + timedelta(hours=1), status=2)
    verdict = assess(lines, now=START + timedelta(hours=1, minutes=10))

    assert verdict["status"] == "ok"
    assert verdict["consecutive_failures"] == 1


def test_two_failed_cycles_reach_the_default_threshold():
    lines = (
        cycle(START)
        + cycle(START + timedelta(hours=1), status=1)
        + cycle(START + timedelta(hours=2), status=1)
    )
    verdict = assess(lines, now=START + timedelta(hours=2, minutes=10))

    assert verdict["status"] == "alert"
    assert verdict["consecutive_failures"] == 2


def test_a_stage_that_stopped_being_scheduled_is_stale_not_silent():
    """No failures to count — the marker simply ages past the threshold."""
    verdict = assess(cycle(START), now=START + timedelta(hours=6))

    assert verdict["status"] == "alert"
    assert any("newest successful cycle is" in r for r in verdict["reasons"])


def test_an_empty_log_is_an_alert_not_a_pass():
    verdict = assess([], now=START)

    assert verdict["status"] == "alert"
    assert verdict["reasons"] == ["no completed collection cycle found in the log"]


def test_a_cycle_in_progress_is_noted_but_not_an_alert():
    lines = cycle(START) + [f"[{ts(START + timedelta(hours=1))}] AI26 Laskin collection start"]
    verdict = assess(lines, now=START + timedelta(hours=1, minutes=5))

    assert verdict["status"] == "ok"
    assert "has not ended yet" in verdict["note"]


def test_a_killed_cycle_without_an_end_marker_is_visible():
    lines = cycle(START) + [f"[{ts(START + timedelta(hours=1))}] AI26 Laskin collection start"]

    assert trailing_start_without_end(lines) is True


def test_timestamps_with_and_without_a_colon_in_the_offset_parse_the_same():
    a = parse_timestamp("2026-12-01T05:10:03+02:00")
    b = parse_timestamp("2026-12-01T05:10:03+0200")
    c = parse_timestamp("2026-12-01T03:10:03Z")

    assert a == b == c


def test_the_alert_carries_the_reason_the_guard_gave():
    """#552 follow-up: 'failed closed' is not a diagnosis; the guard's own reason is."""
    lines = cycle(START)
    at = START + timedelta(hours=1)
    lines += [
        f"[{ts(at)}] AI26 Laskin collection start",
        f"[{ts(at + timedelta(seconds=2))}] AI26 runtime verification failed closed: "
        "code (LaclauGPT-Data-Collection): unverified checkout state; collection stopped",
        f"[{ts(at + timedelta(seconds=2))}] AI26 Laskin collection end runner_status=2 "
        "(tick partial/interrupted; see status/errors above)",
    ]
    later = START + timedelta(hours=2)
    lines += [
        f"[{ts(later)}] AI26 Laskin collection start",
        f"[{ts(later + timedelta(seconds=2))}] AI26 runtime verification failed closed: "
        "code (LaclauGPT-Data-Collection): unverified checkout state; collection stopped",
        f"[{ts(later + timedelta(seconds=2))}] AI26 Laskin collection end runner_status=2 "
        "(tick partial/interrupted; see status/errors above)",
    ]

    verdict = assess(lines, now=START + timedelta(hours=2, minutes=10))

    assert verdict["status"] == "alert"
    assert verdict["last_failure_detail"] == (
        "code (LaclauGPT-Data-Collection): unverified checkout state"
    )
    assert any("unverified checkout state" in reason for reason in verdict["reasons"])


def test_an_old_style_failure_line_yields_no_reason_rather_than_a_wrong_one():
    lines = cycle(START) + cycle(START + timedelta(hours=1), status=2)
    verdict = assess(lines, now=START + timedelta(hours=1, minutes=10))

    assert verdict["last_failure_detail"] == ""
    assert verdict["status"] == "ok"


def test_the_laskin_variant_of_the_failure_line_is_parsed():
    line = "[2026-12-01T07:10:04+02:00] AI26 Laskin collection runtime verification failed closed; collection stopped"
    assert last_failure_detail([line]) == ""
    line_with_reason = (
        "[2026-12-01T07:10:04+02:00] AI26 Laskin collection runtime verification failed closed: "
        "production checkout must be on main (found feat/553-news-fi-sv); collection stopped"
    )
    assert last_failure_detail([line_with_reason]) == (
        "production checkout must be on main (found feat/553-news-fi-sv)"
    )


def test_replay_ignores_cycles_after_the_assessed_instant():
    """`--now` must replay a past window, not read the future part of the log.

    Without this, replaying the incident at 00:30 saw the 06:10 recovery and reported `ok` with a
    negative age — the one number the tool exists to produce.
    """
    lines = cycle(START)
    for hour in range(1, 13):
        lines += cycle(START + timedelta(hours=hour), status=2)
    lines += cycle(START + timedelta(hours=13))  # recovery, hours after the replay instant

    verdict = assess(lines, now=START + timedelta(hours=6, minutes=20))

    assert verdict["status"] == "alert"
    assert verdict["consecutive_failures"] == 6
    # the clean cycle's end marker lands 25 s after its start
    assert verdict["age_hours"] == pytest.approx(6 + 20 / 60 - 25 / 3600, abs=0.01)
