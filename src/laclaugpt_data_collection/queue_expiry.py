"""Expiry of the human-review backlog (issue #273).

A held record that nobody reviews is not a research finding; it is a queue that grows forever. This
module expires such records — and the way it does it matters more than the fact that it does:

* **Disabled by default.** ``ttl_days=0`` selects nothing. Turning expiry on is a researcher's
  decision about retention, taken with dry-run counts in hand.
* **Expiry is not rejection.** An expired record keeps its own status and reason, so "we did not get to
  it" never becomes "we decided against it" — a distinction that matters when someone later asks why
  a record is not in the corpus.
* **Archive before expiry.** If the snapshot cannot be written, nothing is expired.
* **Bounded and oldest-first.** A batch limit, ordered by ``hold_since``, so a run is interruptible and
  a backlog drains deterministically.
* **Never touches work in flight.** Approved, collected, promoted or leased records are skipped;
  pending work that a worker currently holds is not expired underneath it.

The module is deliberately free of storage imports: it takes entries in, returns a plan, and calls back
to expire them. That keeps it testable without a database and usable from either store.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

#: Statuses that expiry may act on. Everything else is somebody else's decision.
EXPIRABLE_STATUSES = frozenset({"pending", "hold"})
#: Statuses that must never be expired, named so the skip is explicit rather than incidental.
PROTECTED_STATUSES = frozenset({"approved", "not_approved", "expired", "promoted"})
REASON = "review_hold_ttl"


class Archive(Protocol):
    def write(self, event: dict[str, Any], *, now: datetime) -> Any: ...


@dataclass(frozen=True)
class ExpiryPlan:
    candidates: tuple[dict[str, Any], ...] = ()
    skipped: tuple[tuple[str, str], ...] = field(default=())
    ttl_days: int = 0

    @property
    def count(self) -> int:
        return len(self.candidates)

    def reasons(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for _, reason in self.skipped:
            counts[reason] = counts.get(reason, 0) + 1
        return counts


@dataclass(frozen=True)
class ExpiryResult:
    expired: tuple[str, ...] = ()
    failed: tuple[tuple[str, str], ...] = ()
    dry_run: bool = True

    @property
    def count(self) -> int:
        return len(self.expired)


def _as_utc(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return None


def plan_expiry(
    entries: Iterable[dict[str, Any]],
    *,
    now: datetime,
    ttl_days: int,
    batch_size: int = 100,
) -> ExpiryPlan:
    """Select the held records whose review window has elapsed.

    ``hold_since`` — not ``published_at`` — is the clock: the question is how long a record has waited
    for a human, and a fresh post can wait just as long as an old one.
    """
    if ttl_days <= 0 or batch_size <= 0:
        return ExpiryPlan(ttl_days=max(0, ttl_days))

    now = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    cutoff = now - timedelta(days=ttl_days)
    skipped: list[tuple[str, str]] = []
    eligible: list[tuple[datetime, dict[str, Any]]] = []

    for entry in entries:
        key = str(entry.get("url_key") or entry.get("_id") or "")
        status = str(entry.get("status") or "").casefold()

        if status in PROTECTED_STATUSES:
            skipped.append((key, f"protected_status:{status}"))
            continue
        if status not in EXPIRABLE_STATUSES:
            skipped.append((key, f"unknown_status:{status or 'missing'}"))
            continue

        lease = _as_utc(entry.get("lease_until"))
        if lease is not None and lease > now:
            # A worker holds this record right now; expiring it would delete work in flight.
            skipped.append((key, "lease_active"))
            continue

        held_since = _as_utc(entry.get("hold_since"))
        if held_since is None:
            skipped.append((key, "hold_since_unknown"))
            continue
        if held_since > cutoff:
            skipped.append((key, "within_ttl"))
            continue
        eligible.append((held_since, entry))  # type: ignore[arg-type]

    eligible.sort(
        key=lambda pair: (pair[0], str(pair[1].get("url_key") or pair[1].get("_id") or ""))
    )
    return ExpiryPlan(
        candidates=tuple(entry for _, entry in eligible[:batch_size]),
        skipped=tuple(skipped),
        ttl_days=ttl_days,
    )


def expire(
    plan: ExpiryPlan,
    *,
    now: datetime,
    archive: Archive | None = None,
    mark_expired: Callable[[str, dict[str, Any]], Any],
    dry_run: bool = True,
) -> ExpiryResult:
    """Expire the planned records, archiving each one first.

    Returns what happened instead of raising: a caller running nightly needs a count, not a traceback.
    """
    if dry_run:
        return ExpiryResult(dry_run=True)

    expired: list[str] = []
    failed: list[tuple[str, str]] = []
    for entry in plan.candidates:
        key = str(entry.get("url_key") or entry.get("_id") or "")
        if archive is None:
            failed.append((key, "archive_required"))
            continue
        try:
            archive.write(
                {**entry, "status": "expired", "expired_at": now.isoformat(), "reason": REASON},
                now=now,
            )
        except OSError:
            # Archive failure prevents expiry, exactly as it prevents promotion.
            failed.append((key, "archive_error:write_or_verification_failed"))
            continue
        try:
            mark_expired(
                key,
                {"status": "expired", "expired_at": now, "reason": REASON, "expiry_policy": REASON},
            )
        except Exception as exc:  # noqa: BLE001 - a store error is a finding, not a crash
            failed.append((key, f"store_error:{exc}"))
            continue
        expired.append(key)

    return ExpiryResult(expired=tuple(expired), failed=tuple(failed), dry_run=False)
