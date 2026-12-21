"""Issue #273 — promotion out of the incoming queue and the archival that must precede it.

The clauses under test: only relevant + approved + fresh records promote; promotion is idempotent and
crash-safe; an archive failure prevents promotion; a collected URL is not re-fetched; and the CSV
archives carry both promoted and held cohorts, checksummed, without handing a spreadsheet an executable
payload.
"""

from __future__ import annotations

import csv
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from laclaugpt_data_collection.promotion import (
    CsvArchive,
    MemoryDestination,
    MemoryOutbox,
    PromotionKind,
    PromotionService,
    archive_queue,
    csv_safe,
)
from laclaugpt_data_collection.url_registry import (
    MemoryStore,
    Status,
    UrlRegistry,
)

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
URL = "https://example.org/post/1"


class _BrokenArchive:
    def write(self, event: dict[str, object], *, now: datetime) -> object:
        raise OSError("disk full")


def _service(archive: object | None = None) -> PromotionService:
    registry = UrlRegistry(MemoryStore(), project_id="ai26", policy_version="p1")
    service = PromotionService(
        registry,
        MemoryOutbox(),
        MemoryDestination(),
        archive=archive,  # type: ignore[arg-type]
        policy_version="p1",
    )
    return service


def _approved(service: PromotionService, *, published: datetime | None = None) -> None:
    lease = service.registry.reserve(
        URL, now=NOW, published_at=published or NOW - timedelta(hours=1)
    )
    service.registry.mark_collected(URL, now=NOW, lease_token=lease.lease_token)
    service.registry.set_approval(URL, status=Status.APPROVED, now=NOW)


class PromotionGateTests(unittest.TestCase):
    def test_pending_record_is_not_promoted(self) -> None:
        service = _service()
        service.registry.reserve(URL, now=NOW)
        outcome = service.promote(URL, now=NOW)
        self.assertIs(outcome.kind, PromotionKind.SKIPPED_NOT_APPROVED)
        self.assertFalse(service.destination.records)

    def test_unknown_url_is_not_promoted(self) -> None:
        outcome = _service().promote("https://example.org/never-seen", now=NOW)
        self.assertIs(outcome.kind, PromotionKind.SKIPPED_NOT_APPROVED)
        self.assertEqual(outcome.reason, "unknown_url")

    def test_stale_record_is_not_promoted(self) -> None:
        service = _service()
        _approved(service, published=NOW - timedelta(days=9))
        outcome = service.promote(URL, now=NOW)
        self.assertIs(outcome.kind, PromotionKind.SKIPPED_NOT_FRESH)
        self.assertEqual(outcome.reason, "not_fresh:too_old")

    def test_undated_record_is_not_promoted(self) -> None:
        service = _service()
        _approved(service)
        service.registry.store.update(
            service.registry.project_id,
            service.registry.entry(URL)["url_key"],
            {"published_at": None},
        )
        outcome = service.promote(URL, now=NOW)
        self.assertIs(outcome.kind, PromotionKind.SKIPPED_NOT_FRESH)

    def test_approved_fresh_record_promotes_exactly_once(self) -> None:
        service = _service()
        _approved(service)
        first = service.promote(URL, now=NOW)
        second = service.promote(URL, now=NOW)
        self.assertIs(first.kind, PromotionKind.PROMOTED)
        self.assertIs(second.kind, PromotionKind.SKIPPED_ALREADY_PROMOTED)
        self.assertEqual(len(service.destination.records), 1)
        self.assertEqual(len(service.outbox.events), 1)

    def test_destination_already_holding_the_record_blocks_a_second_write(self) -> None:
        service = _service()
        _approved(service)
        key = service.registry.entry(URL)["url_key"]
        service.destination.put_if_absent(service.identity(URL), {"url_key": key})
        outcome = service.promote(URL, now=NOW)
        self.assertIs(outcome.kind, PromotionKind.SKIPPED_ALREADY_PROMOTED)
        self.assertIsNone(service.outbox.get(service.identity(URL)))

    def test_archive_failure_prevents_promotion(self) -> None:
        service = _service(archive=_BrokenArchive())
        _approved(service)
        outcome = service.promote(URL, now=NOW)
        self.assertIs(outcome.kind, PromotionKind.FAILED_ARCHIVE)
        self.assertFalse(service.destination.records)
        self.assertEqual(service.outbox.events, {})
        # The incoming record is still there to retry from.
        self.assertIsNotNone(service.registry.entry(URL))

    def test_archived_promotion_records_a_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            service = _service(archive=CsvArchive(Path(tmp)))
            _approved(service)
            outcome = service.promote(URL, now=NOW)
            self.assertIs(outcome.kind, PromotionKind.PROMOTED)
            assert outcome.archive is not None
            self.assertEqual(outcome.archive.rows, 1)
            self.assertTrue(Path(outcome.archive.path).exists())
            self.assertEqual(len(outcome.archive.sha256), 64)


class ArchivalTests(unittest.TestCase):
    def test_formula_payload_is_neutralised(self) -> None:
        self.assertEqual(csv_safe('=HYPERLINK("http://evil")'), '\'=HYPERLINK("http://evil")')
        self.assertEqual(csv_safe("+1"), "'+1")
        self.assertEqual(csv_safe("@cmd"), "'@cmd")
        self.assertEqual(csv_safe("ordinary text"), "ordinary text")
        self.assertEqual(csv_safe(None), "")

    def test_manifest_matches_the_written_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            archive = CsvArchive(Path(tmp))
            manifest = archive.write(
                {"url_key": "url:abc", "status": "approved", "policy_version": "p1"}, now=NOW
            )
            payload = Path(manifest.path).read_bytes()
            import hashlib

            self.assertEqual(hashlib.sha256(payload).hexdigest(), manifest.sha256)
            stored = json.loads(Path(manifest.path).with_suffix(".manifest.json").read_text())
            self.assertEqual(stored["rows"], manifest.rows)
            self.assertEqual(stored["sha256"], manifest.sha256)

    def test_no_partial_file_is_left_behind(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            CsvArchive(Path(tmp)).write({"url_key": "url:abc"}, now=NOW)
            leftovers = list(Path(tmp).rglob("*.tmp"))
            self.assertEqual(leftovers, [])

    def test_cohort_archive_names_the_cohort_and_counts_rows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rows = [
                {"url_key": "url:a", "status": "pending", "canonical_url": "https://example.org/a"},
                {"url_key": "url:b", "status": "expired", "canonical_url": "https://example.org/b"},
            ]
            manifest = archive_queue(rows, Path(tmp), now=NOW, tag="held")
            self.assertEqual(manifest.rows, 2)
            self.assertIn("held.csv", manifest.path)
            with Path(manifest.path).open(encoding="utf-8") as handle:
                records = list(csv.DictReader(handle))
            self.assertEqual({record["status"] for record in records}, {"pending", "expired"})

    def test_archived_headers_are_stable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            manifest = archive_queue([], Path(tmp), now=NOW, tag="empty")
            with Path(manifest.path).open(encoding="utf-8") as handle:
                header = next(csv.reader(handle))
            self.assertIn("policy_version", header)
            self.assertIn("expired_at", header)


class NoRefetchTests(unittest.TestCase):
    def test_promotion_does_not_reserve_the_url_again(self) -> None:
        service = _service()
        _approved(service)
        before = service.registry.entry(URL)
        service.promote(URL, now=NOW)
        after = service.registry.entry(URL)
        self.assertEqual(before["attempts"], after["attempts"])
        self.assertIsNotNone(after["collected_at"])


if __name__ == "__main__":
    unittest.main()


def test_mongo_race_restart_scope_expiry_and_verified_archive(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from unittest.mock import patch

    import mongomock
    import pytest

    from laclaugpt_data_collection.promotion import IncomingUrls, verify_archive

    db = mongomock.MongoClient(tz_aware=True).test
    def queue(project="one"):
        return IncomingUrls(db, project, tmp_path, allowed=lambda u: u.startswith("https://example.org/"))

    live = queue()
    with ThreadPoolExecutor(8) as pool:
        leases = list(pool.map(lambda _: live.reserve(URL, now=NOW), range(16)))
    assert sum(x.may_fetch for x in leases) == 1
    assert queue("two").reserve(URL, now=NOW).may_fetch
    with pytest.raises(ValueError):
        live.reserve("https://example.net/private", now=NOW)
    later = NOW + timedelta(hours=1)
    replacement = live.reserve(URL, now=later)
    assert not live.complete(next(x for x in leases if x.may_fetch), ref="old", now=later)
    assert live.complete(replacement, ref="held", now=later)
    assert not queue().reserve(URL, now=later).may_fetch
    for i, age in enumerate([168, 1, 169, -0.01, None]):
        url = URL + str(i)
        date = later - timedelta(hours=age) if age is not None else None
        lease = live.reserve(url, now=later, published_at=date)
        assert live.complete(lease, ref=str(i), now=later)
        live.registry.set_approval(url, status=Status.APPROVED, now=later)
    assert [row["source_ref"] for row in queue().ready(later)] == ["1", "0"]
    with patch.object(db.jobs, "update_one", side_effect=OSError("interrupted")), pytest.raises(OSError):
        live.dispatch(db.jobs, now=later)
    assert queue().dispatch(db.jobs, now=later) == 2
    assert queue().dispatch(db.jobs, now=later) == 0
    assert db.jobs.count_documents({}) == 2
    assert queue().handoff({"source_url": URL+"1"}, now=later)
    with pytest.raises(ValueError):
        queue().handoff({"source_url": URL+"1"}, now=later+timedelta(days=8))
    assert queue().expire_held(now=later+timedelta(days=3)) == 0
    assert queue().expire_held(now=later+timedelta(days=3), ttl_days=1) == 1
    paths = list(tmp_path.rglob("*.csv"))
    assert len(paths) == 3
    assert all(len(verify_archive(path)) == 1 for path in paths)
    paths[0].write_bytes(b"damaged")
    with pytest.raises(OSError):
        verify_archive(paths[0])


def test_shared_hook_and_approval_race(tmp_path):
    import mongomock
    import pytest

    from laclaugpt_data_collection.promotion import IncomingUrls, verify_archive

    db = mongomock.MongoClient().test
    queue = IncomingUrls(db, "study", tmp_path, allowed=lambda _: True)
    with pytest.raises(ValueError):
        queue.reserve(URL + "?access_token=synthetic", now=NOW)
    def failed(_):
        raise OSError("interruption")
    with pytest.raises(OSError):
        queue.collect(URL, clock=lambda: NOW, fetch=failed)
    assert queue.collect(URL, clock=lambda: NOW, fetch=lambda _: ("reference", NOW), source="browser")
    assert not queue.collect(URL, clock=lambda: NOW, fetch=failed, source="feed")
    assert len(verify_archive(Path(queue.snapshot(now=NOW).path))) == 1
    write = queue.archive.write
    def approve(event, *, now):
        queue.registry.set_approval(URL, status=Status.APPROVED, now=now)
        return write(event, now=now)
    queue.archive.write = approve
    assert queue.expire_held(now=NOW+timedelta(days=2), ttl_days=1) == 0
    assert queue.registry.entry(URL)["status"] == "approved"
