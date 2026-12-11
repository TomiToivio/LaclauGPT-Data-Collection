"""Synthetic tests for the digital-ethnography session hold (issue #749, umbrella #328 §2).

Offline by construction: the "collection" is a dict-backed double, so these run in CI without Mongo, and
no browser, backend or model is involved. What is being protected is the invariant the acceptance
criterion names — a session releases nothing until the researcher stops capture *and* submits a validated
report, and no retry, crash, expiry or "Collect This" mark can move a session out of hold.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

import pytest
from pydantic import ValidationError

from laclaugpt_data_collection.ethnography_session import (
    MAX_OBSERVATIONS,
    EthnographySession,
    Observation,
    SessionHoldError,
    SessionState,
    Target,
    load_session,
    new_session,
    observation_id,
    save_session,
)
from laclaugpt_data_collection.field_reports import (
    Author,
    FieldReport,
    compute_report_id,
)

SESSION_ID = "a" * 32
START = datetime(2026, 12, 11, 9, 0, tzinfo=timezone.utc)


class FakeCollection:
    """Only what save_session/load_session use: enough to prove idempotency and re-validation."""

    def __init__(self) -> None:
        self.documents: dict[str, dict[str, Any]] = {}

    def find_one(self, query: dict[str, Any], projection: dict[str, Any] | None = None) -> Any:
        document = self.documents.get(query["_id"])
        if document is None:
            return None
        return {key: document[key] for key in projection} if projection else dict(document)

    def update_one(self, query: dict[str, Any], update: dict[str, Any], upsert: bool = False) -> None:
        document = {**self.documents.get(query["_id"], {}), **update["$set"]}
        document["_id"] = query["_id"]
        self.documents[query["_id"]] = document


def observation(index: int = 0, *, stable_id: str = "7300000000000000001", label: str = "acct_old",
                platform: str = "tiktok", url: str = "https://www.tiktok.com/@acct_old/video/7300000000000000001",
                at: datetime | None = None) -> Observation:
    return Observation(
        observation_id=observation_id(
            session_id=SESSION_ID, platform=platform, stable_id=stable_id, encounter_index=index
        ),
        platform=platform,  # type: ignore[arg-type]
        source_url=url,
        target=Target(kind="post", stable_id=stable_id, label=label),
        encounter_index=index,
        encountered_at=at or START + timedelta(minutes=index),
    )


def report(*, studies: list[str] | None = None, start: datetime | None = None,
           end: datetime | None = None, author_type: str = "human",
           task_id: str = "de-session-1") -> FieldReport:
    studies = studies or ["ai26"]
    report_date = date(2026, 12, 11)
    return FieldReport(
        report_id=compute_report_id(
            task_id=task_id, report_date=report_date, author_type=author_type, studies=studies
        ),
        task_id=task_id,
        report_date=report_date,
        window_start=start or START,
        window_end=end or START + timedelta(hours=2),
        author=Author(type=author_type, reference="tomi"),  # type: ignore[arg-type]
        studies=studies,  # type: ignore[arg-type]
        observations=[],
        trends=["A held session is not an answer."],
    )


def session(**overrides: Any) -> EthnographySession:
    values: dict[str, Any] = dict(
        session_id=SESSION_ID,
        project="ai26",
        dataset="tiktok-de",
        researcher="tomi",
        study="ai26",
        started_at=START,
        ttl_hours=None,
    )
    values.update(overrides)
    return new_session(**values)


# -- the hold ------------------------------------------------------------------------------
def test_a_new_session_is_open_and_the_tour_must_not_navigate() -> None:
    open_session = session()
    assert open_session.state is SessionState.OPEN
    assert open_session.tour_paused is True


def test_nothing_is_eligible_before_a_report_is_submitted() -> None:
    held = session().capture(observation(0)).stop(at=START + timedelta(minutes=30))
    assert held.eligible() == ()
    with pytest.raises(SessionHoldError):
        held.release()


def test_stop_freezes_the_set_without_approving_it() -> None:
    held = session().capture(observation(0)).capture(observation(1))
    stopped = held.stop(at=START + timedelta(minutes=30))
    assert stopped.state is SessionState.STOPPED_AWAITING_REPORT
    assert stopped.eligible() == ()
    with pytest.raises(SessionHoldError):
        stopped.capture(observation(2))


def test_capture_keeps_encounter_order_and_ignores_a_repeat_of_the_same_target() -> None:
    held = (
        session()
        .capture(observation(1, stable_id="7300000000000000002"))
        .capture(observation(0, stable_id="7300000000000000001"))
    )
    # Same stable target seen again, displayed under a new handle: not a new observation.
    renamed = observation(2, stable_id="7300000000000000001", label="acct_new")
    held = held.capture(renamed)
    assert held.duplicates_ignored == 1
    assert [obs.encounter_index for obs in held.observations] == [1, 0]
    assert {obs.target.stable_id for obs in held.observations} == {
        "7300000000000000001",
        "7300000000000000002",
    }


def test_collect_this_marks_relevance_and_cannot_release() -> None:
    held = session().capture(observation(0))
    marked = held.mark_relevant(held.observations[0].observation_id)
    assert marked.observations[0].relevant is True
    assert marked.eligible() == ()
    with pytest.raises(SessionHoldError):
        marked.release()


# -- submission ----------------------------------------------------------------------------
def test_submit_turns_the_hold_into_a_release() -> None:
    held = session().capture(observation(0)).stop(at=START + timedelta(minutes=30))
    submitted = held.submit(report(), at=START + timedelta(minutes=40))
    assert submitted.state is SessionState.SUBMITTED
    assert submitted.tour_paused is False
    decision = submitted.release()
    assert [obs.encounter_index for obs in decision.observations] == [0]
    assert decision.already_released is False


def test_submit_requires_a_human_report() -> None:
    held = session().capture(observation(0)).stop(at=START + timedelta(minutes=30))
    with pytest.raises(SessionHoldError, match="human-authored"):
        held.submit(report(author_type="agent"))


def test_submit_refuses_a_report_for_another_study() -> None:
    held = session().capture(observation(0)).stop(at=START + timedelta(minutes=30))
    with pytest.raises(SessionHoldError, match="do not include"):
        held.submit(report(studies=["fi27"]))


def test_submit_refuses_a_report_window_that_does_not_cover_the_session() -> None:
    held = session().capture(observation(0)).stop(at=START + timedelta(minutes=30))
    late = report(start=START + timedelta(hours=1), end=START + timedelta(hours=3))
    with pytest.raises(SessionHoldError, match="does not cover"):
        held.submit(late)


def test_an_empty_session_releases_nothing() -> None:
    submitted = session().stop(at=START + timedelta(minutes=5)).submit(report())
    decision = submitted.release()
    assert decision.observations == ()
    assert decision.handoff_key  # still a key, so a retry is recognised as the same (empty) handoff


# -- retries, crashes, expiry ---------------------------------------------------------------
def test_a_lost_acknowledgement_retries_to_the_same_handoff_key() -> None:
    submitted = (
        session().capture(observation(0)).capture(observation(1))
        .stop(at=START + timedelta(minutes=30)).submit(report())
    )
    first = submitted.release()
    # The worker never got the receipt and retries: same key, same set, and it says so.
    second = submitted.release()
    assert first.handoff_key == second.handoff_key
    assert second.already_released is False  # not yet recorded as enqueued


def test_release_is_idempotent_once_recorded() -> None:
    submitted = session().capture(observation(0)).stop(at=START + timedelta(minutes=30)).submit(report())
    key = submitted.release().handoff_key
    recorded = submitted.mark_released()
    retry = recorded.release()
    assert retry.handoff_key == key
    assert retry.already_released is True


def test_a_restarted_browser_reloads_a_stopped_session_still_held() -> None:
    collection = FakeCollection()
    stopped = session().capture(observation(0)).stop(at=START + timedelta(minutes=30))
    assert save_session(collection, stopped) == "inserted"
    reloaded = load_session(collection, SESSION_ID)
    assert reloaded.state is SessionState.STOPPED_AWAITING_REPORT
    assert reloaded.eligible() == ()
    with pytest.raises(SessionHoldError):
        reloaded.release()


def test_saving_the_same_session_twice_updates_the_same_document() -> None:
    collection = FakeCollection()
    submitted = session().stop(at=START + timedelta(minutes=5)).submit(report())
    assert save_session(collection, submitted) == "inserted"
    assert save_session(collection, submitted) == "updated"
    assert list(collection.documents) == [SESSION_ID]
    # The stored document reloads as the same submitted session, not as a newer or older state.
    assert load_session(collection, SESSION_ID).state is SessionState.SUBMITTED


def test_an_expired_session_is_discarded_and_releases_nothing() -> None:
    held = session(ttl_hours=1).capture(observation(0)).stop(at=START + timedelta(minutes=30))
    expired = held.expire(now=START + timedelta(hours=2))
    assert expired.state is SessionState.DISCARDED
    assert expired.observations == ()
    with pytest.raises(SessionHoldError):
        expired.release()


def test_a_session_inside_its_budget_is_not_expired() -> None:
    held = session(ttl_hours=1).capture(observation(0))
    assert held.expire(now=START + timedelta(minutes=10)).state is SessionState.OPEN


# -- scope and input limits ------------------------------------------------------------------
def test_a_cross_project_request_is_refused() -> None:
    held = session()
    held.require_scope(project="ai26", dataset="tiktok-de")
    with pytest.raises(SessionHoldError, match="belongs to"):
        held.require_scope(project="ep24", dataset="tiktok-de")


def test_discard_is_terminal_and_never_an_implicit_submit() -> None:
    discarded = session().capture(observation(0)).discard(reason="researcher changed their mind")
    assert discarded.state is SessionState.DISCARDED
    assert discarded.observations == ()
    with pytest.raises(SessionHoldError):
        discarded.submit(report())


def test_credentials_and_non_public_urls_are_refused_synthetic() -> None:
    # Assembled rather than written out: a literal "user:pass@host" fixture trips the repository's
    # secret scanner, and a test about credential rejection should not look like a leaked credential.
    credentialled = "https://" + "user" + ":" + "pass" + "@www.tiktok.com/@a/video/1"
    with pytest.raises(ValidationError):
        observation(0, url=credentialled)
    with pytest.raises(ValidationError):
        observation(0, url="http://www.tiktok.com:8080/@a/video/1")


def test_a_session_cannot_grow_past_the_bounding_limit() -> None:
    held = session()
    for index in range(MAX_OBSERVATIONS):
        held = held.capture(observation(index, stable_id=f"id-{index}"))
    with pytest.raises(SessionHoldError, match="exceeds"):
        held.capture(observation(MAX_OBSERVATIONS, stable_id="one-too-many"))


def test_encounter_index_out_of_range_is_refused() -> None:
    with pytest.raises(ValidationError):
        observation(MAX_OBSERVATIONS + 1)
