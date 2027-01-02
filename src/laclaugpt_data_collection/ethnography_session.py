"""Digital-ethnography session hold (issue #749; umbrella #328 §2).

A digital-ethnography session is **held**: observations captured while the researcher browses an
authorized public platform are not eligible for the collection handoff until the researcher both stops
capture *and* submits a validated, versioned field report. Stopping freezes the observation set — it does
not approve it — and nothing else releases observations. A crash, a restart, a lost acknowledgement or a
"Collect This" mark can never move a session out of hold.

The rules this module encodes, one per line of the acceptance criterion:

* **State only moves forward:** ``open → stopped_awaiting_report → submitted`` (or ``discarded`` from
  either live state). ``submitted`` and ``discarded`` are terminal.
* **Stopping freezes, submitting releases.** Before ``submit`` the eligible set is empty, so a caller
  cannot enqueue early even by accident.
* **The report must belong to the session:** same study, and a window that covers the session. A report
  for another project, study or window is refused rather than accepted and ignored.
* **Release is idempotent.** The handoff key is derived from the session, the report and the frozen
  observation ids, so a retried delivery produces the same key and the same set — no double enqueue.
* **Identity is stable.** An observation is keyed by the platform's stable id, never by a display name;
  a renamed account is the same target, not a new one.

Offline: no network, no database. ``save_session``/``load_session`` take any object with the Mongo
collection methods the field-report store already uses.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .field_reports import FieldReport, Study, public_url

SchemaVersion = Literal["ethnography_session_v1"]
SCHEMA_VERSION: SchemaVersion = "ethnography_session_v1"
#: Sessions live beside the field reports, in their own collection: a held session is not a report.
SESSION_COLLECTION = "laclaugpt_ai26_fi27_ethnography_sessions"

Platform = Literal["tiktok", "instagram", "x"]
TargetKind = Literal["post", "thread", "account", "hashtag", "query"]

#: A capture that exceeded this is a bug or an attack, not a browsing session.
MAX_OBSERVATIONS = 500


class SessionState(StrEnum):
    """The only states a session may be in. ``SUBMITTED`` and ``DISCARDED`` are terminal."""

    OPEN = "open"
    STOPPED_AWAITING_REPORT = "stopped_awaiting_report"
    SUBMITTED = "submitted"
    DISCARDED = "discarded"


class SessionHoldError(RuntimeError):
    """An operation the hold refuses: wrong state, wrong scope, or a report that is not this session's."""


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime | None) -> str | None:
    return None if moment is None else moment.astimezone(timezone.utc).isoformat()


class Target(StrictModel):
    """What was encountered, identified the way the platform identifies it.

    ``stable_id`` is the identity. ``label`` is the display handle as it was at capture time: it is
    context, it may change, and it must never be used to match a later post to this one.
    """

    kind: TargetKind
    stable_id: str = Field(min_length=1, max_length=200)
    label: str | None = Field(default=None, max_length=200)


class Observation(StrictModel):
    """One eligible item actually encountered during a visible session."""

    observation_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    platform: Platform
    source_url: str = Field(max_length=2048)
    target: Target
    encounter_index: int = Field(ge=0, le=MAX_OBSERVATIONS)
    encountered_at: datetime
    #: The researcher pressed "Collect This". Relevance is a mark, never a release.
    relevant: bool = False

    @field_validator("source_url")
    @classmethod
    def _public(cls, value: str) -> str:
        return public_url(value)

    @field_validator("encountered_at")
    @classmethod
    def _aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("encountered_at must be timezone-aware (UTC)")
        return value.astimezone(timezone.utc)


def observation_id(*, session_id: str, platform: str, stable_id: str, encounter_index: int) -> str:
    """Deterministic id: the same item seen twice in one session is one observation."""
    material = f"{SCHEMA_VERSION}|{session_id}|{platform}|{stable_id}|{encounter_index}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:32]


def handoff_key(*, session_id: str, report_id: str, observations: Iterable[Observation]) -> str:
    """Stable idempotency key for the collection handoff, recomputable after any retry."""
    ids = "|".join(sorted(obs.observation_id for obs in observations))
    material = f"{SCHEMA_VERSION}|handoff|{session_id}|{report_id}|{ids}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:32]


@dataclass(frozen=True)
class ReleaseDecision:
    """What a release produced. ``already_released`` tells a retry it does not need to enqueue again."""

    handoff_key: str
    observations: tuple[Observation, ...]
    already_released: bool


class EthnographySession(StrictModel):
    """The record of one researcher-driven session. Immutable content, forward-only state."""

    schema_version: SchemaVersion = SCHEMA_VERSION
    session_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    project: str = Field(min_length=1, max_length=120)
    dataset: str = Field(min_length=1, max_length=120)
    researcher: str = Field(min_length=1, max_length=200)
    study: Study
    started_at: datetime
    stopped_at: datetime | None = None
    submitted_at: datetime | None = None
    expires_at: datetime | None = None
    state: SessionState = SessionState.OPEN
    observations: tuple[Observation, ...] = ()
    duplicates_ignored: int = Field(default=0, ge=0)
    report_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    report_revision: str | None = Field(default=None, max_length=64)
    discarded_reason: str | None = Field(default=None, max_length=500)
    released: bool = False

    @field_validator("started_at", "stopped_at", "submitted_at", "expires_at")
    @classmethod
    def _aware(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("session timestamps must be timezone-aware (UTC)")
        return value.astimezone(timezone.utc)

    # -- the tour reads this: manual mode must not navigate the researcher's tab ----------------
    @property
    def tour_paused(self) -> bool:
        """True while a human is driving. The tour endpoint must not navigate this session's tab."""
        return self.state in (SessionState.OPEN, SessionState.STOPPED_AWAITING_REPORT)

    # -- lifecycle ---------------------------------------------------------------------------
    def capture(self, observation: Observation) -> EthnographySession:
        """Add one encountered item while the session is open.

        A repeat of the same stable target is ignored rather than double-counted, because a researcher
        who scrolls back has not seen a new item — and a renamed account is the same target, not a new
        one, which is why the check is on ``(platform, stable_id)`` and never on the display label.
        """
        if self.state is not SessionState.OPEN:
            raise SessionHoldError(f"capture is closed in state {self.state.value!r}")
        seen = {(obs.platform, obs.target.stable_id) for obs in self.observations}
        if (observation.platform, observation.target.stable_id) in seen:
            return self.model_copy(update={"duplicates_ignored": self.duplicates_ignored + 1})
        if len(self.observations) >= MAX_OBSERVATIONS:
            raise SessionHoldError(f"session exceeds {MAX_OBSERVATIONS} observations")
        return self.model_copy(update={"observations": (*self.observations, observation)})

    def require_scope(self, *, project: str, dataset: str) -> None:
        """Every server request names its scope; a mismatch is refused rather than ignored."""
        if (project, dataset) != (self.project, self.dataset):
            raise SessionHoldError(
                f"session belongs to {self.project}/{self.dataset}, not {project}/{dataset}"
            )

    def expire(self, *, now: datetime | None = None) -> EthnographySession:
        """Discard a live session past its expiry. An expired session releases nothing."""
        if self.expires_at is None or self.state not in (
            SessionState.OPEN,
            SessionState.STOPPED_AWAITING_REPORT,
        ):
            return self
        if (now or _now()) < self.expires_at:
            return self
        return self.discard(reason="session expired before a field report was submitted")

    def mark_relevant(self, observation_id_value: str) -> EthnographySession:
        """Press "Collect This". Marks, never releases; legal while held."""
        if self.state not in (SessionState.OPEN, SessionState.STOPPED_AWAITING_REPORT):
            raise SessionHoldError(f"relevance cannot be marked in state {self.state.value!r}")
        found = False
        marked = []
        for obs in self.observations:
            if obs.observation_id == observation_id_value:
                found = True
                marked.append(obs.model_copy(update={"relevant": True}))
            else:
                marked.append(obs)
        if not found:
            raise SessionHoldError("unknown observation in this session")
        return self.model_copy(update={"observations": tuple(marked)})

    def stop(self, *, at: datetime | None = None) -> EthnographySession:
        """Freeze the observation set. This is not an approval."""
        if self.state is not SessionState.OPEN:
            raise SessionHoldError(f"stop is not legal in state {self.state.value!r}")
        return self.model_copy(
            update={"state": SessionState.STOPPED_AWAITING_REPORT, "stopped_at": at or _now()}
        )

    def submit(self, report: FieldReport, *, at: datetime | None = None) -> EthnographySession:
        """Release the hold by attaching the researcher's validated report.

        Refused when the report belongs to a different study or does not cover the session window: a
        mismatched submission is an error, not an approval of whatever is in the queue.
        """
        if self.state is not SessionState.STOPPED_AWAITING_REPORT:
            raise SessionHoldError(f"submit is not legal in state {self.state.value!r}")
        if self.study not in report.studies:
            raise SessionHoldError(
                f"report studies {sorted(report.studies)} do not include this session's study {self.study!r}"
            )
        if report.author.type != "human":
            raise SessionHoldError("a digital-ethnography release requires a human-authored field report")
        stopped = self.stopped_at or self.started_at
        if report.window_start > self.started_at or report.window_end < stopped:
            raise SessionHoldError("report window does not cover the session")
        revision = hashlib.sha256(report.model_dump_json().encode("utf-8")).hexdigest()[:32]
        return self.model_copy(
            update={
                "state": SessionState.SUBMITTED,
                "submitted_at": at or _now(),
                "report_id": report.report_id,
                "report_revision": revision,
            }
        )

    def discard(self, *, reason: str = "researcher discarded the session") -> EthnographySession:
        """Drop the session without releasing anything. Terminal, and never an implicit submit."""
        if self.state in (SessionState.SUBMITTED, SessionState.DISCARDED):
            raise SessionHoldError(f"discard is not legal in state {self.state.value!r}")
        return self.model_copy(
            update={"state": SessionState.DISCARDED, "discarded_reason": reason, "observations": ()}
        )

    # -- release -----------------------------------------------------------------------------
    def eligible(self) -> tuple[Observation, ...]:
        """The observations a handoff may enqueue — empty until the session is submitted."""
        if self.state is not SessionState.SUBMITTED:
            return ()
        return tuple(sorted(self.observations, key=lambda obs: obs.encounter_index))

    def release(self) -> ReleaseDecision:
        """Authorise the frozen set for the existing collection handoff, idempotently."""
        if self.state is not SessionState.SUBMITTED or self.report_id is None:
            raise SessionHoldError("nothing may be released before a field report is submitted")
        observations = self.eligible()
        return ReleaseDecision(
            handoff_key=handoff_key(
                session_id=self.session_id, report_id=self.report_id, observations=observations
            ),
            observations=observations,
            already_released=self.released,
        )

    def mark_released(self) -> EthnographySession:
        """Record that the handoff was enqueued. A retry of the same key changes nothing."""
        return self.model_copy(update={"released": True})


def new_session(
    *,
    session_id: str,
    project: str,
    dataset: str,
    researcher: str,
    study: Study,
    started_at: datetime | None = None,
    ttl_hours: float | None = 12.0,
) -> EthnographySession:
    """Open a session. The caller owns the id; it must be stable across a browser restart.

    ``ttl_hours`` is a hold budget, not a retention rule: an expired session is discarded *without*
    releasing its observations, so a forgotten tab cannot enqueue a half-finished ethnography later.
    """
    started = started_at or _now()
    return EthnographySession(
        session_id=session_id,
        project=project,
        dataset=dataset,
        researcher=researcher,
        study=study,
        started_at=started,
        expires_at=None if ttl_hours is None else started + timedelta(hours=ttl_hours),
    )


# -- storage ---------------------------------------------------------------------------------
#: Fields the store owns, not the contract.
STORAGE_MANAGED_FIELDS = frozenset({"_id", "updated_at"})


def save_session(collection: Any, session: EthnographySession) -> str:
    """Idempotent upsert of the whole session. Returns ``inserted`` or ``updated``.

    The document is written whole rather than patched field-by-field: a hold that half-applied (state
    submitted, observations older) is worse than a retry that rewrites the same state.
    """
    document = session.model_dump(mode="json")
    before = collection.find_one({"_id": session.session_id}, {"_id": 1})
    collection.update_one(
        {"_id": session.session_id},
        {"$set": {**document, "updated_at": _iso(_now())}},
        upsert=True,
    )
    return "updated" if before else "inserted"


def load_session(collection: Any, session_id: str) -> EthnographySession:
    """Read a session back, re-validated: a stored session cannot lie about itself."""
    document = collection.find_one({"_id": session_id})
    if not document:
        raise SessionHoldError(f"unknown session {session_id!r}")
    payload = {key: value for key, value in document.items() if key not in STORAGE_MANAGED_FIELDS}
    return EthnographySession.model_validate(payload)


class ManualCapture:
    """Opt-in private, single-study service for the existing Firefox capture handler.

    approved maps exact public permalinks to (platform, native post ID, account ID).
    The operator owns that mapping, live membership and revocation lists. No browser
    text or credentials enter the automatic collector or the release queue.
    """

    def __init__(
        self,
        database,
        *,
        project,
        dataset,
        study,
        secret,
        memberships,
        revoked,
        approved,
        clock=_now,
    ):
        from .distributed_jobs import JobLeaseStore

        self.db = database
        self.project, self.dataset, self.study = project, dataset, study
        self.secret, self.memberships, self.revoked = secret, memberships, revoked
        self.approved, self.clock = approved, clock
        self.jobs = JobLeaseStore(database.collection_jobs, clock=clock)

    def paused(self):
        return (
            self.db.manual_sessions.find_one(
                {
                    "data.project": self.project,
                    "data.dataset": self.dataset,
                    "data.state": {"$in": ["open", "stopped_awaiting_report"]},
                    "data.expires_at": {"$gt": self.clock().isoformat().replace("+00:00", "Z")},
                }
            )
            is not None
        )

    def reviewed_account_notes(self, token, platform, account_id):
        from .de_access import verify_token

        grant = verify_token(
            token,
            secret=self.secret,
            now=self.clock(),
            memberships=self.memberships,
            revoked=self.revoked,
        )
        if (
            not isinstance(account_id, str)
            or not account_id
            or platform not in ("tiktok", "x", "instagram")
            or grant.project != self.project
            or grant.dataset != self.dataset
        ):
            raise SessionHoldError("invalid scope")
        return list(
            self.db.manual_account_notes.find(
                {
                    "project": self.project,
                    "dataset": self.dataset,
                    "study": self.study,
                    "platform": platform,
                    "target": account_id,
                    "review": "accepted",
                    "author": grant.researcher,
                }
            )
        )

    def request(self, token, body):
        if self.memberships is None or not token:
            raise SessionHoldError("membership required")
        import json
        from urllib.parse import urlsplit

        from .de_access import verify_token
        from .field_reports import compute_report_id

        now = self.clock()
        grant = verify_token(
            token, secret=self.secret, now=now, memberships=self.memberships, revoked=self.revoked
        )
        sid = body["session"]
        grant.require_scope(project=self.project, dataset=self.dataset, session_id=sid)
        if not isinstance(sid, str) or len(sid) != 32:
            raise SessionHoldError("bad session")
        if body.get("study") != self.study:
            raise SessionHoldError("study mismatch")
        action = body["action"]
        keys = {"session", "action", "study"}
        extra = {
            "observe": {"url", "context"},
            "note": {"observation", "kind", "text"},
            "submit": {"manifest", "report"},
        }
        if set(body) != keys | extra.get(action, set()):
            raise SessionHoldError("unexpected fields")
        limit = self.db.manual_limits.find_one_and_update(
            {"_id": sid + now.strftime("-%Y%m%d%H%M")},
            {"$inc": {"count": 1}},
            upsert=True,
            return_document=True,
        )
        if limit["count"] > 60:
            raise SessionHoldError("request limit")
        sessions = self.db.manual_sessions
        if action == "start":
            session = new_session(
                session_id=sid,
                project=self.project,
                dataset=self.dataset,
                researcher=grant.researcher,
                study=self.study,
                started_at=now,
            )
            sessions.update_one(
                {"_id": sid},
                {
                    "$setOnInsert": {
                        "data": session.model_dump(mode="json"),
                        "revision": 0,
                        "accounts": {},
                    }
                },
                upsert=True,
            )
        row = sessions.find_one({"_id": sid})
        if not row:
            raise SessionHoldError("unknown session")
        session = EthnographySession.model_validate(row["data"])
        session.require_scope(project=self.project, dataset=self.dataset)
        if session.researcher != grant.researcher or session.study != self.study:
            raise SessionHoldError("wrong owner")
        if action == "discard" and session.state == SessionState.DISCARDED:
            return {"state": "discarded", "items": [], "receipt": None, "manifest": None}
        if action != "discard" and session.expire(now=now).state == SessionState.DISCARDED:
            raise SessionHoldError("discarded or expired")
        before = session
        updates = {}
        scope = {
            "project": self.project,
            "dataset": self.dataset,
            "study": self.study,
            "author": grant.researcher,
            "session": sid,
        }
        obs = session.observations
        manifest = hashlib.sha256(
            json.dumps(
                [sid, row["data"]["observations"], row.get("contexts", {})], sort_keys=True
            ).encode()
        ).hexdigest()
        if action == "observe":
            url = body["url"]
            parsed = urlsplit(url)
            if (
                parsed.scheme != "https"
                or parsed.query
                or parsed.fragment
                or url not in self.approved
                or body["context"] not in ("feed", "search", "profile", "other")
            ):
                raise SessionHoldError("unapproved observation")
            platform, post, account = self.approved[url]
            oid = observation_id(
                session_id=sid, platform=platform, stable_id=post, encounter_index=len(obs)
            )
            session = session.capture(
                Observation(
                    observation_id=oid,
                    platform=platform,
                    source_url=url,
                    target=Target(kind="post", stable_id=post),
                    encounter_index=len(obs),
                    encountered_at=now,
                    relevant=True,
                )
            )
            if len(session.observations) > len(obs):
                updates["accounts." + oid] = account
                updates["contexts." + oid] = body["context"]
        elif action == "note":
            if session.state != SessionState.OPEN:
                raise SessionHoldError("notes frozen")
            item = next((o for o in obs if o.observation_id == body["observation"]), None)
            kind = body["kind"]
            note = body["text"].strip()
            if not item or kind not in ("post", "account") or not 1 <= len(note) <= 2000:
                raise SessionHoldError("invalid note")
            target = (
                row["accounts"][item.observation_id] if kind == "account" else item.target.stable_id
            )
            if not target:
                raise SessionHoldError("no stable identity")
            key = hashlib.sha256(f"{sid}|{kind}|{item.observation_id}|{note}".encode()).hexdigest()
            self.db[f"manual_{kind}_notes"].update_one(
                {"_id": key},
                {
                    "$setOnInsert": {
                        **scope,
                        "target": target,
                        "platform": item.platform,
                        "text": note,
                        "observation": item.observation_id,
                        "review": "pending",
                        "revision": 1,
                    }
                },
                upsert=True,
            )
        elif action == "stop" and session.state == SessionState.OPEN:
            session = session.stop(at=now)
        elif action == "discard":
            session = session.discard()
        elif action == "submit":
            fields = body["report"]
            if (
                not isinstance(fields, dict)
                or not obs
                or not session.stopped_at
                or body["manifest"] != manifest
                or set(fields)
                != {
                    "objective",
                    "context",
                    "selection",
                    "observations",
                    "interpretation",
                    "exclusions",
                    "limitations",
                }
                or not all(
                    isinstance(v, str) and 1 <= len(v.strip()) <= 2000 for v in fields.values()
                )
            ):
                raise SessionHoldError("report or acknowledgement incomplete")
            date = session.started_at.date()
            rid = compute_report_id(
                task_id=sid, report_date=date, author_type="human", studies=[self.study]
            )
            report = FieldReport.model_validate(
                dict(
                    report_id=rid,
                    task_id=sid,
                    report_date=date,
                    window_start=session.started_at,
                    window_end=session.stopped_at,
                    author={"type": "human", "reference": grant.researcher},
                    studies=[self.study],
                    research_questions=[fields["objective"]],
                    methods=fields["selection"],
                    limitations=[fields["limitations"]],
                    coverage_gaps=[fields["exclusions"]],
                    provenance={
                        "context": fields["context"],
                        "observations": fields["observations"],
                        "manifest": manifest,
                    },
                    observations=[
                        {"study": self.study, "interpretation": fields["interpretation"]}
                    ],
                )
            )
            if session.state == SessionState.SUBMITTED:
                if row["report"] != report.model_dump(mode="json"):
                    raise SessionHoldError("changed retry")
            else:
                session = session.submit(report, at=now)
                updates["report"] = report.model_dump(mode="json")
        elif action not in ("start", "status", "stop"):
            raise SessionHoldError("unknown action")

        # Compare-and-set before external writes. A restart can finish the same immutable
        # report and replay job IDs. No unsubmitted session is a work source.
        if session != before:
            updates["data"] = session.model_dump(mode="json")
            if not sessions.update_one(
                {"_id": sid, "revision": row["revision"]},
                {"$set": updates, "$inc": {"revision": 1}},
            ).matched_count:
                raise SessionHoldError("refresh session")
        receipt = None
        if session.state == SessionState.SUBMITTED:
            decision = session.release()
            if not decision.already_released:
                document = updates.get("report") or row["report"]
                self.db.manual_reports.update_one(
                    {"_id": session.report_id},
                    {
                        "$setOnInsert": {
                            **scope,
                            "document": document,
                            "review": "submitted",
                            "revision": 1,
                        }
                    },
                    upsert=True,
                )
                self.jobs.enqueue(
                    [
                        {
                            "kind": "ethnography",
                            "job_id": decision.handoff_key + "-" + o.observation_id,
                            "session": sid,
                            "observation": o.observation_id,
                            "source_url": o.source_url,
                            "project": self.project,
                            "dataset": self.dataset,
                        }
                        for o in decision.observations
                    ]
                )
                sessions.update_one({"_id": sid}, {"$set": {"data.released": True}})
            receipt = decision.handoff_key
        return {
            "state": session.state.value,
            "receipt": receipt,
            "manifest": manifest if session.stopped_at else None,
            "items": [{"id": o.observation_id, "url": o.source_url} for o in session.observations],
        }
