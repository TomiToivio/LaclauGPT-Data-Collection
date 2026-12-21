"""End-to-end lifecycle integration for the URL registry (#773).

Exercises the path the issue's closeout check demands: collector reservation
through worker-start recheck, project-scoped queue isolation, freshness gating
(unknown/future held), durable outbox resumption after an interrupted
promotion, and archive-gated compare-and-set expiry.

Synthetic fixtures only: in-memory stores, temporary archive roots, no network
and no live database.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from laclaugpt_data_collection.promotion import (
    CsvArchive,
    MemoryDestination,
    MemoryOutbox,
    PromotionKind,
    PromotionService,
)
from laclaugpt_data_collection.queue_expiry import expire, plan_expiry
from laclaugpt_data_collection.url_registry import (
    FRESHNESS_WINDOW_HOURS,
    Freshness,
    MemoryStore,
    ReserveKind,
    Status,
    UrlRegistry,
    publication_freshness,
    url_key,
)

NOW = datetime(2026, 1, 8, 12, 0, tzinfo=timezone.utc)
URL = "https://example.org/post/1"


class _BrokenArchive:
    def write(self, event, *, now):
        raise OSError("archive unavailable")


def _approved_collected(registry: UrlRegistry, url: str = URL, published_at=NOW):
    """Drive one record to the approved+collected state a worker rechecks."""
    reservation = registry.reserve(url, now=NOW, published_at=published_at)
    assert reservation.may_fetch
    registry.mark_collected(url, now=NOW, lease_token=reservation.lease_token)
    registry.set_approval(url, status=Status.APPROVED, now=NOW, reason="relevant")
    return reservation


def test_collector_reservation_through_worker_recheck_is_one_gate():
    registry = UrlRegistry(MemoryStore(), project_id="fixture")

    reservation = registry.reserve(URL, now=NOW, published_at=NOW)
    assert reservation.kind is ReserveKind.RESERVED

    # A worker starting before approval is refused, and told why.
    assert registry.may_process(URL, now=NOW) == (False, "not_approved:pending")
    registry.set_approval(URL, status=Status.APPROVED, now=NOW)
    # Approval without a completed fetch is still not processable.
    assert registry.may_process(URL, now=NOW) == (False, "not_collected")

    registry.mark_collected(URL, now=NOW, lease_token=reservation.lease_token)
    assert registry.may_process(URL, now=NOW) == (True, "ok")
    entry = registry.entry(URL)
    assert entry["collected_at"] is not None
    assert "lease_token" not in entry


def test_stale_lease_is_fenced_and_late_worker_cannot_finalize():
    store = MemoryStore()
    first = UrlRegistry(store, project_id="fixture", lease_seconds=10)
    stale = first.reserve(URL, now=NOW, published_at=NOW)

    later = NOW + timedelta(seconds=10)
    second = UrlRegistry(store, project_id="fixture", lease_seconds=10)
    takeover = second.reserve(URL, now=later)
    assert takeover.may_fetch and takeover.lease_token != stale.lease_token
    assert takeover.entry["attempts"] == 2

    assert first.mark_collected(URL, now=later, lease_token=stale.lease_token) is None
    assert first.mark_collected(URL, now=later, lease_token=takeover.lease_token) is not None


def test_project_scoped_queue_keeps_same_url_independent():
    store = MemoryStore()
    left = UrlRegistry(store, project_id="left")
    right = UrlRegistry(store, project_id="right")

    a = left.reserve(URL, now=NOW, published_at=NOW)
    b = right.reserve(URL, now=NOW, published_at=NOW)
    assert a.may_fetch and b.may_fetch

    # One project's lease must not finalize the other project's entry.
    assert left.mark_collected(URL, now=NOW, lease_token=b.lease_token) is None
    assert left.mark_collected(URL, now=NOW, lease_token=a.lease_token) is not None

    left.set_approval(URL, status=Status.APPROVED, now=NOW)
    assert left.may_process(URL, now=NOW) == (True, "ok")
    assert right.may_process(URL, now=NOW) == (False, "not_approved:pending")


def test_freshness_gate_holds_unknown_and_future_dates():
    boundary = NOW - timedelta(hours=FRESHNESS_WINDOW_HOURS)
    assert publication_freshness(NOW - timedelta(hours=1), NOW) is Freshness.FRESH
    assert publication_freshness(boundary, NOW) is Freshness.FRESH  # boundary eligible
    assert publication_freshness(boundary - timedelta(seconds=1), NOW) is Freshness.TOO_OLD
    assert publication_freshness(NOW + timedelta(hours=1), NOW) is Freshness.FUTURE
    assert publication_freshness(None, NOW) is Freshness.UNKNOWN
    assert publication_freshness("not-a-date", NOW) is Freshness.UNKNOWN

    future_registry = UrlRegistry(MemoryStore(), project_id="fixture")
    _approved_collected(future_registry, published_at=NOW + timedelta(hours=1))
    assert future_registry.may_process(URL, now=NOW) == (False, "not_fresh:future")

    unknown_registry = UrlRegistry(MemoryStore(), project_id="fixture")
    _approved_collected(unknown_registry, published_at=None)
    assert unknown_registry.may_process(URL, now=NOW) == (False, "not_fresh:unknown")


def test_durable_outbox_resumes_interrupted_promotion(tmp_path):
    registry = UrlRegistry(MemoryStore(), project_id="fixture")
    _approved_collected(registry)
    outbox, destination = MemoryOutbox(), MemoryDestination()
    service = PromotionService(
        registry, outbox, destination, archive=CsvArchive(tmp_path), policy_version="v1"
    )

    # Simulate a crash after the outbox freeze but before the destination write.
    identity = service.identity(URL)
    frozen = outbox.put_if_absent(
        identity,
        {
            "url_key": url_key(URL),
            "promoted_at": NOW.isoformat(),
            "archive_at": NOW.isoformat(),
            "policy_version": "v1",
        },
    )

    resumed = service.promote(URL, now=NOW)
    assert resumed.kind is PromotionKind.PROMOTED
    assert resumed.archive is None  # reused the frozen snapshot; did not re-fetch or re-archive
    assert destination.get(identity) == frozen
    assert len(outbox.events) == 1  # no duplicate outbox row

    again = service.promote(URL, now=NOW)
    assert again.kind is PromotionKind.SKIPPED_ALREADY_PROMOTED


def test_archive_failure_blocks_promotion(tmp_path):
    registry = UrlRegistry(MemoryStore(), project_id="fixture")
    _approved_collected(registry)
    outbox, destination = MemoryOutbox(), MemoryDestination()
    service = PromotionService(registry, outbox, destination, archive=_BrokenArchive())

    outcome = service.promote(URL, now=NOW)
    assert outcome.kind is PromotionKind.FAILED_ARCHIVE
    assert destination.records == {}
    assert outbox.events == {}


def test_expiry_is_archive_gated_and_skips_protected_and_leased():
    held_old = {
        "url_key": "url:old",
        "status": "pending",
        "hold_since": (NOW - timedelta(days=30)).isoformat(),
    }
    held_older = {
        "url_key": "url:older",
        "status": "hold",
        "hold_since": (NOW - timedelta(days=40)).isoformat(),
    }
    protected = {
        "url_key": "url:approved",
        "status": "approved",
        "hold_since": (NOW - timedelta(days=30)).isoformat(),
    }
    leased = {
        "url_key": "url:leased",
        "status": "pending",
        "hold_since": (NOW - timedelta(days=30)).isoformat(),
        "lease_until": (NOW + timedelta(hours=1)).isoformat(),
    }
    fresh_hold = {
        "url_key": "url:recent",
        "status": "pending",
        "hold_since": (NOW - timedelta(days=1)).isoformat(),
    }
    no_clock = {"url_key": "url:noclock", "status": "pending"}

    entries = [held_old, held_older, protected, leased, fresh_hold, no_clock]
    plan = plan_expiry(entries, now=NOW, ttl_days=14)

    assert [e["url_key"] for e in plan.candidates] == ["url:older", "url:old"]  # oldest first
    reasons = plan.reasons()
    assert reasons["protected_status:approved"] == 1
    assert reasons["lease_active"] == 1
    assert reasons["within_ttl"] == 1
    assert reasons["hold_since_unknown"] == 1

    marked: list[tuple[str, dict]] = []
    result = expire(plan, now=NOW, archive=None, mark_expired=lambda k, p: marked.append((k, p)), dry_run=False)
    assert result.count == 0 and marked == []
    assert ("url:older", "archive_required") in result.failed

    marked.clear()
    result = expire(
        plan,
        now=NOW,
        archive=CsvArchive(Path("/tmp") / f"c773-expiry-{NOW.timestamp()}"),
        mark_expired=lambda k, p: marked.append((k, p)),
        dry_run=False,
    )
    assert result.count == 2
    assert [k for k, _ in marked] == ["url:older", "url:old"]
    assert all(p["status"] == "expired" and p["reason"] == "review_hold_ttl" for _, p in marked)


def test_expiry_archive_error_prevents_marking():
    entry = {
        "url_key": "url:old",
        "status": "pending",
        "hold_since": (NOW - timedelta(days=30)).isoformat(),
    }
    plan = plan_expiry([entry], now=NOW, ttl_days=14)
    marked: list[str] = []
    result = expire(
        plan,
        now=NOW,
        archive=_BrokenArchive(),
        mark_expired=lambda k, p: marked.append(k),
        dry_run=False,
    )
    assert result.count == 0 and marked == []
    assert ("url:old", "archive_error:write_or_verification_failed") in result.failed


def test_csv_archive_writes_and_verifies_a_readable_snapshot(tmp_path):
    archive = CsvArchive(tmp_path)
    manifest = archive.write({"url_key": "url:a", "promoted_at": NOW.isoformat()}, now=NOW)
    assert manifest.rows == 1
    assert len(manifest.sha256) == 64
    assert Path(manifest.path).exists()
