"""Issue #273 — the URL registry and the seven-day freshness window.

These are the acceptance clauses of the incoming-queue section that can be proven without a live
MongoDB: concurrent arrivals, URL variants, retries, failed-fetch leases, restart recovery,
"collected is never re-collected", approval versus expiry, and the boundary arithmetic of the hard
seven-day window.
"""

from __future__ import annotations

import threading
import unittest
from datetime import datetime, timedelta, timezone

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

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)


def _registry(**kwargs: object) -> UrlRegistry:
    return UrlRegistry(MemoryStore(), project_id="ai26", policy_version="stage0-v1", **kwargs)  # type: ignore[arg-type]


class CanonicalIdentityTests(unittest.TestCase):
    def test_url_variants_share_one_key(self) -> None:
        variants = [
            "https://example.org/post/1",
            "https://example.org/post/1/",
            "HTTPS://Example.org/post/1",
            "https://example.org/post/1?utm_source=x&utm_medium=y",
            "https://example.org/post/1#section",
        ]
        keys = {url_key(url) for url in variants}
        self.assertEqual(len(keys), 1, msg=f"variants produced {keys}")

    def test_meaningful_query_parameters_are_preserved(self) -> None:
        first = url_key("https://example.org/read?id=42")
        second = url_key("https://example.org/read?id=43")
        self.assertNotEqual(first, second)

    def test_x_share_parameters_do_not_split_one_post(self) -> None:
        clean = url_key("https://x.com/user/status/123")
        shared = url_key("https://twitter.com/user/status/123?s=20&t=abc")
        self.assertEqual(clean, shared)


class ReservationTests(unittest.TestCase):
    def test_first_arrival_reserves_and_second_sees_a_busy_lease(self) -> None:
        registry = _registry()
        first = registry.reserve("https://example.org/a", now=NOW)
        second = registry.reserve("https://example.org/a", now=NOW + timedelta(seconds=5))
        self.assertIs(first.kind, ReserveKind.RESERVED)
        self.assertTrue(first.may_fetch)
        self.assertIs(second.kind, ReserveKind.LEASE_BUSY)
        self.assertFalse(second.may_fetch)

    def test_expired_lease_is_recoverable_after_a_crash(self) -> None:
        registry = _registry(lease_seconds=60)
        registry.reserve("https://example.org/a", now=NOW)
        later = registry.reserve("https://example.org/a", now=NOW + timedelta(seconds=61))
        self.assertIs(later.kind, ReserveKind.RESERVED)
        self.assertEqual(later.entry["attempts"], 2)

    def test_collected_url_is_never_reserved_again(self) -> None:
        registry = _registry()
        lease = registry.reserve("https://example.org/a", now=NOW)
        registry.mark_collected("https://example.org/a", now=NOW, lease_token=lease.lease_token)
        again = registry.reserve("https://example.org/a", now=NOW + timedelta(days=30))
        self.assertIs(again.kind, ReserveKind.ALREADY_COLLECTED)

    def test_failed_fetch_is_retryable_and_not_mistaken_for_collected(self) -> None:
        registry = _registry(lease_seconds=60)
        lease = registry.reserve("https://example.org/a", now=NOW)
        registry.mark_failed(
            "https://example.org/a",
            now=NOW,
            reason="http_503",
            lease_token=lease.lease_token,
        )
        entry = registry.entry("https://example.org/a")
        self.assertIsNone(entry.get("collected_at"))
        self.assertEqual(entry["last_error"], "http_503")
        retry = registry.reserve("https://example.org/a", now=NOW)
        self.assertIs(retry.kind, ReserveKind.RESERVED)

    def test_concurrent_collectors_produce_exactly_one_reservation(self) -> None:
        registry = _registry(lease_seconds=600)
        kinds: list[ReserveKind] = []
        lock = threading.Lock()

        def attempt() -> None:
            result = registry.reserve("https://example.org/race", now=NOW)
            with lock:
                kinds.append(result.kind)

        threads = [threading.Thread(target=attempt) for _ in range(12)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(kinds.count(ReserveKind.RESERVED), 1, msg=str(kinds))
        self.assertEqual(kinds.count(ReserveKind.LEASE_BUSY), 11, msg=str(kinds))


class ApprovalTests(unittest.TestCase):
    def test_may_process_requires_approved_and_fresh(self) -> None:
        registry = _registry()
        url = "https://example.org/a"
        lease = registry.reserve(url, now=NOW, published_at=NOW - timedelta(days=1))
        registry.mark_collected(url, now=NOW, lease_token=lease.lease_token)
        self.assertEqual(registry.may_process(url, now=NOW), (False, "not_approved:pending"))

        registry.set_approval(url, status=Status.APPROVED, now=NOW)
        self.assertEqual(registry.may_process(url, now=NOW), (True, "ok"))

    def test_unknown_url_cannot_be_processed(self) -> None:
        self.assertEqual(
            _registry().may_process("https://example.org/absent", now=NOW), (False, "unknown_url")
        )

    def test_expiry_is_not_a_rejection(self) -> None:
        registry = _registry()
        url = "https://example.org/a"
        registry.reserve(url, now=NOW)
        registry.expire(url, now=NOW + timedelta(days=30))
        entry = registry.entry(url)
        self.assertEqual(entry["status"], Status.EXPIRED.value)
        self.assertNotEqual(entry["status"], Status.NOT_APPROVED.value)
        self.assertIn("expired_at", entry)

    def test_approved_collected_record_is_not_expirable(self) -> None:
        registry = _registry()
        url = "https://example.org/a"
        lease = registry.reserve(url, now=NOW)
        registry.mark_collected(url, now=NOW, lease_token=lease.lease_token)
        registry.set_approval(url, status=Status.APPROVED, now=NOW)
        with self.assertRaises(ValueError):
            registry.expire(url, now=NOW)

    def test_rejection_status_is_distinct_and_retained(self) -> None:
        registry = _registry()
        url = "https://example.org/a"
        registry.reserve(url, now=NOW)
        registry.set_approval(url, status=Status.NOT_APPROVED, now=NOW, reason="off_topic")
        entry = registry.entry(url)
        self.assertEqual(entry["status"], Status.NOT_APPROVED.value)
        self.assertEqual(entry["reason"], "off_topic")


class FreshnessTests(unittest.TestCase):
    def test_boundary_is_inclusive(self) -> None:
        at_boundary = NOW - timedelta(hours=FRESHNESS_WINDOW_HOURS)
        just_older = NOW - timedelta(hours=FRESHNESS_WINDOW_HOURS, seconds=1)
        self.assertIs(publication_freshness(at_boundary, NOW), Freshness.FRESH)
        self.assertIs(publication_freshness(just_older, NOW), Freshness.TOO_OLD)

    def test_missing_and_unparseable_dates_go_to_metadata_review(self) -> None:
        self.assertIs(publication_freshness(None, NOW), Freshness.UNKNOWN)
        self.assertIs(publication_freshness("", NOW), Freshness.UNKNOWN)
        self.assertIs(publication_freshness("not-a-date", NOW), Freshness.UNKNOWN)

    def test_future_date_is_not_fresh(self) -> None:
        self.assertIs(publication_freshness(NOW + timedelta(seconds=1), NOW), Freshness.FUTURE)

    def test_iso_strings_and_naive_datetimes_are_accepted(self) -> None:
        self.assertIs(publication_freshness("2026-12-09T06:00:00Z", NOW), Freshness.FRESH)
        naive = datetime(2026, 12, 9, 6, 0)
        self.assertIs(publication_freshness(naive, NOW), Freshness.FRESH)

    def test_undated_registry_entry_cannot_be_processed(self) -> None:
        registry = _registry()
        url = "https://example.org/a"
        lease = registry.reserve(url, now=NOW)  # no published_at
        registry.mark_collected(url, now=NOW, lease_token=lease.lease_token)
        registry.set_approval(url, status=Status.APPROVED, now=NOW)
        self.assertEqual(registry.may_process(url, now=NOW), (False, "not_fresh:unknown"))

    def test_old_post_collected_recently_is_still_too_old(self) -> None:
        registry = _registry()
        url = "https://example.org/a"
        published = NOW - timedelta(days=9)
        lease = registry.reserve(url, now=NOW, published_at=published)
        registry.mark_collected(url, now=NOW, lease_token=lease.lease_token)
        registry.set_approval(url, status=Status.APPROVED, now=NOW)
        self.assertEqual(registry.may_process(url, now=NOW), (False, "not_fresh:too_old"))


if __name__ == "__main__":
    unittest.main()
