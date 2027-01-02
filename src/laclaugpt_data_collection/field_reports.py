"""Versioned AI26/FI27 field-report contract (issue #629, acceptance item 5).

A daily ethnography report is an interpretation, and the pipeline needs it to be an *identifiable,
reproducible* interpretation rather than a markdown file that a human happens to read. This module
defines that record once, so that the human and the agent submit through the same validation path and
Analysis/Visualization can consume a stable shape.

Design rules, all of them from the standing mandate:

* **Stable identity.** ``report_id`` is derived from what the report *is* (scope, date, author type,
  task), not from when it was saved, so a retry after a failed delivery updates the same document
  instead of creating a twin. The id is re-verified on load, so a hand-written id cannot lie.
* **Interpretation is not evidence.** Original speech lives in ``AttributedPassage``; the agent's
  reading lives in ``Observation.interpretation``. They are never the same field.
* **No historical migration.** Nothing here reads or rewrites existing records. A record without a
  ``digital_ethnography`` reference is valid, and this module only ever adds that reference.
* **Delivery is a separate axis from content.** Archiving, Telegram, email and MongoDB have their own
  outcomes, because "the report exists" and "the report reached Tomi" are different claims.

Offline: no network, no database. ``save_field_report`` takes any object with ``update_one``.
"""

from __future__ import annotations

import hashlib
from datetime import date, datetime, timezone
from typing import Any, Literal
from collections.abc import Sequence
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SchemaVersion = Literal["field_report_v1"]
SCHEMA_VERSION: SchemaVersion = "field_report_v1"

#: Confirmed default target. Callers may override the name, but the schema does not change with it.
DEFAULT_COLLECTION = "laclaugpt_ai26_fi27_field_reports"

AuthorType = Literal["human", "agent"]
Study = Literal["ai26", "fi27"]
Finding = Literal["detected", "not_detected", "abstain"]
#: ``email`` is retained for historical documents only (the 2026-12-07 report records a failed mail
#: leg). The owner discontinued the mail channel on 2026-12-08: new reports do not carry it, nothing
#: attempts SMTP/IMAP, and a missing mail credential is not a blocker.
Channel = Literal["telegram", "email", "repository", "mongodb"]
DeliveryStatus = Literal["delivered", "failed", "skipped", "pending"]
ProcessingStatus = Literal["pending", "claimed", "done", "failed"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


def public_url(value: str) -> str:
    """Reject anything that could smuggle credentials or a non-public port into provenance."""
    parsed = urlsplit(value)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("public HTTP(S) URL required")
    if parsed.username or parsed.password:
        raise ValueError("credentials are not allowed in a source URL")
    if parsed.port not in (80, 443, None):
        raise ValueError("nonstandard ports are not supported")
    return value


class Author(StrictModel):
    type: AuthorType
    #: GitHub handle for a human, agent/node identifier for a machine. Not a display name.
    reference: str = Field(min_length=1, max_length=120)


class Revisions(StrictModel):
    paper: str | None = Field(default=None, max_length=128)
    schema_version: str = Field(default=SCHEMA_VERSION, max_length=64)
    codebook: str | None = Field(default=None, max_length=128)


class AttributedPassage(StrictModel):
    """Original speech. Quotes here are evidence; nothing in this model is an interpretation."""

    source_url: str = Field(max_length=2048)
    passage: str = Field(min_length=1, max_length=4000)
    speaker: str | None = Field(default=None, max_length=200)
    time_context: str | None = Field(default=None, max_length=120)

    @field_validator("source_url")
    @classmethod
    def _public(cls, value: str) -> str:
        return public_url(value)


class Observation(StrictModel):
    study: Study
    interpretation: str = Field(min_length=1, max_length=4000)
    evidence_urls: list[str] = Field(default_factory=list, max_length=20)
    attributed_passages: list[AttributedPassage] = Field(default_factory=list, max_length=20)
    alternative_readings: list[str] = Field(default_factory=list, max_length=10)
    finding: Finding = "abstain"
    uncertainty: str | None = Field(default=None, max_length=2000)

    @field_validator("evidence_urls")
    @classmethod
    def _public_all(cls, values: list[str]) -> list[str]:
        for value in values:
            public_url(value)
        return values


class DeliveryOutcome(StrictModel):
    channel: Channel
    status: DeliveryStatus
    detail: str | None = Field(default=None, max_length=500)
    at: datetime | None = None


class ProcessingState(StrictModel):
    analysis: ProcessingStatus = "pending"
    visualization: ProcessingStatus = "pending"


class FieldReport(StrictModel):
    """One dated AI26/FI27 field report. Immutable content plus mutable delivery/processing state."""

    schema_version: SchemaVersion = SCHEMA_VERSION
    report_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    task_id: str = Field(min_length=1, max_length=160)
    report_date: date
    window_start: datetime
    window_end: datetime
    author: Author
    studies: list[Study] = Field(min_length=1, max_length=2)
    revisions: Revisions = Field(default_factory=Revisions)
    research_questions: list[str] = Field(default_factory=list, max_length=10)
    methods: str | None = Field(default=None, max_length=4000)
    trends: list[str] = Field(default_factory=list, max_length=30)
    news: list[str] = Field(default_factory=list, max_length=30)
    publications: list[str] = Field(default_factory=list, max_length=30)
    observations: list[Observation] = Field(default_factory=list, max_length=60)
    coverage_gaps: list[str] = Field(default_factory=list, max_length=30)
    limitations: list[str] = Field(default_factory=list, max_length=30)
    ingestion_outcomes: list[dict[str, Any]] = Field(default_factory=list, max_length=100)
    delivery: list[DeliveryOutcome] = Field(default_factory=list, max_length=8)
    processing: ProcessingState = Field(default_factory=ProcessingState)
    provenance: dict[str, str] = Field(default_factory=dict)

    @field_validator("window_start", "window_end")
    @classmethod
    def _aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("report window must be timezone-aware (UTC)")
        return value.astimezone(timezone.utc)

    @field_validator("studies")
    @classmethod
    def _unique_studies(cls, values: list[str]) -> list[str]:
        if len(set(values)) != len(values):
            raise ValueError("studies must be unique")
        return values

    @model_validator(mode="after")
    def _window_ordered(self) -> FieldReport:
        if self.window_end <= self.window_start:
            raise ValueError("window_end must be after window_start")
        expected = compute_report_id(
            task_id=self.task_id,
            report_date=self.report_date,
            author_type=self.author.type,
            studies=self.studies,
        )
        if self.report_id != expected:
            raise ValueError(
                "report_id does not match the report it claims to identify; "
                "derive it with compute_report_id()"
            )
        return self


def compute_report_id(
    *,
    task_id: str,
    report_date: date,
    author_type: str,
    studies: Sequence[str],
) -> str:
    """Deterministic identity: a retried delivery must land on the same document, not a twin."""
    scope = ",".join(sorted(set(studies)))
    material = f"{SCHEMA_VERSION}|{report_date.isoformat()}|{scope}|{author_type}|{task_id}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:32]


def save_field_report(collection: Any, report: FieldReport) -> str:
    """Idempotent upsert. Returns ``inserted`` or ``updated``.

    Immutable content is written once and never overwritten, so a retry cannot rewrite history. Only
    the delivery and processing axes move, which is what a retry is actually allowed to change.
    """
    document = report.model_dump(mode="json")
    mutable = {
        "delivery": document["delivery"],
        "processing": document["processing"],
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    immutable = {k: v for k, v in document.items() if k not in mutable}

    before = collection.find_one({"_id": report.report_id}, {"_id": 1})
    collection.update_one(
        {"_id": report.report_id},
        {"$setOnInsert": immutable, "$set": mutable},
        upsert=True,
    )
    return "updated" if before else "inserted"


def attach_digital_ethnography(
    record: dict[str, Any],
    report_id: str,
    observation_indexes: list[int] | None = None,
) -> dict[str, Any]:
    """Return a copy of ``record`` with a reference to a field report.

    A *reference*, never source content: the canonical record keeps its own ``source_url`` and raw
    payload untouched. Absence of this key remains valid, which is why nothing here is required.
    """
    if not isinstance(report_id, str) or not report_id:
        raise ValueError("report_id is required")
    updated = dict(record)
    reference: dict[str, Any] = {"report_id": report_id, "schema_version": SCHEMA_VERSION}
    if observation_indexes:
        reference["observation_indexes"] = list(observation_indexes)
    updated["digital_ethnography"] = reference
    return updated


#: Fields the store owns, not the contract: Mongo's key and the mutable bookkeeping
#: ``save_field_report`` writes beside delivery/processing. A stored document cannot be
#: re-validated while they are still attached (``extra="forbid"``).
STORAGE_MANAGED_FIELDS = frozenset({"_id", "updated_at"})


def validate_document(payload: dict[str, Any]) -> FieldReport:
    """Re-validate a stored document against the contract.

    Drops the fields storage owns (``_id``, ``updated_at``) so the check works on what
    ``save_field_report`` actually wrote, not only on ``model_dump`` output.
    """
    payload = {k: v for k, v in payload.items() if k not in STORAGE_MANAGED_FIELDS}
    return FieldReport.model_validate(payload)
