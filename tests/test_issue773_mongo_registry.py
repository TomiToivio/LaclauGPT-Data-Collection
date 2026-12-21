from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import mongomock
import pytest

from laclaugpt_data_collection.url_registry import (
    MemoryStore,
    MongoStore,
    ReserveKind,
    Status,
    UrlRegistry,
)

NOW = datetime(2026, 1, 2, tzinfo=timezone.utc)
URL = "https://example.org/post/1"


@pytest.fixture(params=["memory", "mongo"])
def store(request):
    if request.param == "mongo":
        return MongoStore(mongomock.MongoClient().fixture.url_registry)
    return MemoryStore()


def test_same_url_is_independent_across_projects(store):
    left = UrlRegistry(store, project_id="left")
    right = UrlRegistry(store, project_id="right")
    a = left.reserve(URL, now=NOW, published_at=NOW)
    b = right.reserve(URL, now=NOW, published_at=NOW)
    assert a.may_fetch and b.may_fetch
    assert left.mark_collected(URL, now=NOW, lease_token=b.lease_token) is None
    assert left.mark_collected(URL, now=NOW, lease_token=a.lease_token) is not None
    left.set_approval(URL, status=Status.APPROVED, now=NOW)
    assert left.may_process(URL, now=NOW) == (True, "ok")
    assert right.may_process(URL, now=NOW) == (False, "not_approved:pending")
    assert right.entry(URL)["collected_at"] is None


def test_competing_collectors_get_one_lease_without_leaking_it(store):
    registry = UrlRegistry(store, project_id="fixture")
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: registry.reserve(URL, now=NOW), range(32)))
    assert sum(result.may_fetch for result in results) == 1
    assert sum(result.kind == ReserveKind.LEASE_BUSY for result in results) == 31
    assert all("lease_token" not in result.entry for result in results if not result.may_fetch)
    assert "lease_token" not in registry.entry(URL)


def test_late_fetch_cannot_finalize_or_release_new_holder(store):
    registry = UrlRegistry(store, project_id="fixture", lease_seconds=10)
    first = registry.reserve(URL, now=NOW)
    later = NOW + timedelta(seconds=10)
    assert registry.mark_collected(URL, now=later, lease_token=first.lease_token) is None
    second = UrlRegistry(store, project_id="fixture", lease_seconds=10).reserve(URL, now=later)
    assert second.may_fetch
    assert second.lease_token != first.lease_token
    assert second.entry["attempts"] == 2
    assert second.entry["first_seen_at"].replace(tzinfo=timezone.utc) == NOW
    assert (
        registry.mark_failed(URL, now=later, reason="late", lease_token=first.lease_token) is None
    )
    assert registry.mark_collected(URL, now=later, lease_token=first.lease_token) is None
    assert registry.mark_collected(URL, now=later, lease_token=second.lease_token) is not None
    assert registry.reserve(URL, now=later).kind == ReserveKind.ALREADY_COLLECTED


def test_manual_approval_without_collection_cannot_dispatch(store):
    registry = UrlRegistry(store, project_id="fixture")
    registry.reserve(URL, now=NOW, published_at=NOW)
    registry.set_approval(URL, status=Status.APPROVED, now=NOW)
    assert registry.may_process(URL, now=NOW) == (False, "not_collected")


def test_archive_keeps_distinct_same_day_batches_and_reuses_identical_bytes(tmp_path):
    from pathlib import Path

    from laclaugpt_data_collection.promotion import archive_queue

    first = archive_queue([{"url_key": "url:a"}], tmp_path, now=NOW)
    second = archive_queue([{"url_key": "url:b"}], tmp_path, now=NOW)
    repeated = archive_queue([{"url_key": "url:a"}], tmp_path, now=NOW)
    assert first.path != second.path
    assert repeated == first
    assert b"url:a" in Path(first.path).read_bytes()
    assert b"url:b" in Path(second.path).read_bytes()
    assert Path(first.path).stat().st_mode & 0o077 == 0


def test_archive_does_not_replace_a_corrupt_prior_snapshot(tmp_path):
    from pathlib import Path

    from laclaugpt_data_collection.promotion import archive_queue

    rows = [{"url_key": "url:a"}]
    receipt = archive_queue(rows, tmp_path, now=NOW)
    Path(receipt.path).write_bytes(b"corrupt")
    with pytest.raises(OSError):
        archive_queue(rows, tmp_path, now=NOW)


def test_promotion_recovers_prepared_event_after_destination_failure():
    from laclaugpt_data_collection.promotion import (
        MemoryDestination,
        MemoryOutbox,
        PromotionKind,
        PromotionService,
    )

    class RetryDestination(MemoryDestination):
        attempts = 0

        def put_if_absent(self, key, record):
            self.attempts += 1
            if self.attempts == 1:
                raise RuntimeError("interrupted destination")
            return super().put_if_absent(key, record)

    registry = UrlRegistry(MemoryStore(), project_id="fixture")
    lease = registry.reserve(URL, now=NOW, published_at=NOW)
    registry.mark_collected(URL, now=NOW, lease_token=lease.lease_token)
    registry.set_approval(URL, status=Status.APPROVED, now=NOW)
    outbox = MemoryOutbox()
    destination = RetryDestination()
    service = PromotionService(registry, outbox, destination)
    with pytest.raises(RuntimeError, match="interrupted destination"):
        service.promote(URL, now=NOW)
    assert destination.records == {}
    prepared = outbox.get(service.identity(URL))
    assert prepared is not None
    outcome = service.promote(URL, now=NOW + timedelta(seconds=1))
    assert outcome.kind == PromotionKind.PROMOTED
    assert destination.get(service.identity(URL)) == prepared
    assert len(outbox.events) == len(destination.records) == 1
