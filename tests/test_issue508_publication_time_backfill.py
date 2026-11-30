"""Re-dating must come from the page, and must never invent a date (#508).

The #508 backfill stored 43 documents whose text is present and whose `handoff` is
`excluded / missing_source_publication_time`. Re-fetching one of those pages today yields its
`article:published_time`, so the records are stale rather than undatable.

The rule these tests protect: the *publisher* decides the date. A re-fetch that still carries no date
leaves the record excluded, because an invented date is invisible and a visible gap is auditable.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from laclaugpt_data_collection.models import CanonicalRecord
from scripts.backfill_ai26_publication_time import repair_one


def _doc(url: str = "https://example.org/article") -> dict:
    return {
        "_id": "abc",
        "project_id": "ai26",
        "source_url": url,
        "arena": "grassroots",
        "collection_id": "ai26",
        "content": {"text": "body text that must not change"},
        "source": {"platform": "web", "created_at": None, "language": "en"},
        "handoff": {
            "status": "excluded",
            "reason": "missing_source_publication_time",
            "published_at": None,
            "revision": "r1",
        },
    }


def _fetcher(created_at: str | None, *, record: bool = True):
    def fetch(url, parent, **kwargs):
        if not record:
            return SimpleNamespace(record=None, status_code=403, error="http_error")
        fresh = CanonicalRecord(source_url=url)
        fresh.source.created_at = created_at
        return SimpleNamespace(record=fresh, status_code=200, error="")

    return fetch


def test_a_page_with_a_date_repairs_the_record():
    decision = repair_one(_doc(), fetch=_fetcher("2026-09-17T10:24:41-04:00"))

    assert decision["status"] == "would_update"
    assert decision["handoff"] == "ready"
    assert decision["created_at"].startswith("2026-09-17")


def test_a_page_without_a_date_leaves_the_record_excluded():
    decision = repair_one(_doc(), fetch=_fetcher(None))

    assert decision["status"] == "undated"
    assert "handoff" not in decision


def test_an_unreachable_page_is_reported_not_guessed():
    decision = repair_one(_doc(), fetch=_fetcher(None, record=False))

    assert decision["status"] == "unavailable"
    assert decision["reason"] == "http_error"


def test_a_date_before_the_floor_stays_excluded_for_that_reason():
    decision = repair_one(_doc(), fetch=_fetcher("2025-03-10T10:00:19+00:00"))

    assert decision["status"] == "stays_excluded"
    assert decision["handoff_reason"] == "before_publication_date_floor"


def test_the_record_without_a_url_is_skipped():
    decision = repair_one(_doc(url=""), fetch=_fetcher("2026-09-17T00:00:00+00:00"))

    assert decision == {"url": "", "status": "skipped", "reason": "no_url"}


def test_apply_writes_the_date_and_keeps_the_previous_handoff():
    from scripts.backfill_ai26_publication_time import apply_one

    class Collection:
        def __init__(self):
            self.calls = []

        def update_one(self, query, update):
            self.calls.append((query, update))
            return SimpleNamespace(matched_count=1)

    doc = _doc()
    decision = repair_one(doc, fetch=_fetcher("2026-09-17T10:24:41-04:00"))
    collection = Collection()

    assert apply_one(collection, doc, decision) is True
    query, update = collection.calls[0]
    assert query["handoff.revision"] == "r1", "the write must be guarded on the revision it read"
    assert update["$set"]["handoff"]["status"] == "ready"
    assert update["$set"]["source.raw_metadata.publication_time_backfill"]["status"] == "excluded"


def test_apply_does_nothing_when_the_page_has_no_date():
    from scripts.backfill_ai26_publication_time import apply_one

    class Collection:
        def update_one(self, query, update):  # pragma: no cover - must not be called
            raise AssertionError("no write without a publisher date")

    assert apply_one(Collection(), _doc(), repair_one(_doc(), fetch=_fetcher(None))) is False


@pytest.mark.parametrize("status", ["skipped", "unavailable", "undated", "stays_excluded"])
def test_only_a_repairable_decision_is_written(status):
    from scripts.backfill_ai26_publication_time import apply_one

    class Collection:
        def update_one(self, query, update):  # pragma: no cover - must not be called
            raise AssertionError("no write for a non-repairable decision")

    assert apply_one(Collection(), _doc(), {"status": status}) is False
