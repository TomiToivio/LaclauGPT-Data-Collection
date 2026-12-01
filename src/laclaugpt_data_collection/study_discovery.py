"""Opt-in study discovery provenance; discovery is not research membership.

The canonical source stays in the existing capture store. Every independent
discovery is an additive sidecar event keyed by source_url, not a second post.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, Protocol

import yaml
from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    field_validator,
    model_validator,
)

from .distributed import validate_project_id
from .models import CanonicalRecord, canonicalize_source_url
from .storage.base import RecordStore
from .storage.remote import _routing_metadata


class DiscoverySource(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    source_id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]*$")
    family: str = Field(min_length=1)
    enabled: StrictBool = False


class DiscoveryStudy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    study_id: str
    version: int = Field(strict=True, gt=0)
    status: Literal["active", "planned", "historical"]
    enabled: StrictBool = False
    scope: str = Field(min_length=1)
    languages: tuple[str, ...] = Field(min_length=1)
    sources: tuple[DiscoverySource, ...] = ()

    @field_validator("study_id")
    @classmethod
    def validate_id(cls, value: str) -> str:
        return validate_project_id(value)

    @model_validator(mode="after")
    def validate_status_and_sources(self) -> DiscoveryStudy:
        if self.enabled and self.status != "active":
            raise ValueError("only active studies can enable discovery")
        if len({source.source_id for source in self.sources}) != len(self.sources):
            raise ValueError("duplicate discovery source id")
        return self


class DiscoveryConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    enabled: StrictBool = False
    studies: tuple[DiscoveryStudy, ...]

    @model_validator(mode="after")
    def unique_studies(self) -> DiscoveryConfig:
        if len({study.study_id for study in self.studies}) != len(self.studies):
            raise ValueError("duplicate discovery study id")
        return self

    def source_for(self, study_id: str, source_id: str) -> DiscoveryStudy | None:
        study = next((item for item in self.studies if item.study_id == study_id), None)
        if study is None:
            raise ValueError(f"unknown discovery study: {study_id}")
        source = next((item for item in study.sources if item.source_id == source_id), None)
        if source is None:
            raise ValueError(f"unknown discovery source: {study_id}/{source_id}")
        return study if self.enabled and study.enabled and source.enabled else None


def load_discovery_config(path: str | Path) -> DiscoveryConfig:
    return DiscoveryConfig.model_validate(yaml.safe_load(Path(path).read_text(encoding="utf-8")))


class DiscoveryEvent(BaseModel):
    """Versioned independent sampling event, never a relevance verdict."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal["1.0"] = "1.0"
    source_url: str = Field(min_length=1)
    study_id: str
    study_version: int = Field(strict=True, gt=0)
    source_id: str = Field(min_length=1)
    capture_id: str = Field(min_length=1)
    discovered_at: AwareDatetime

    @field_validator("source_url")
    @classmethod
    def normalize_url(cls, value: str) -> str:
        identity = canonicalize_source_url(value)
        if not identity:
            raise ValueError("source URL required")
        return identity

    @property
    def event_id(self) -> str:
        # A retry of the same capture is the same event, even if its clock differs.
        identity = [self.source_url, self.study_id, self.study_version, self.source_id, self.capture_id]
        return hashlib.sha256(json.dumps(identity, separators=(",", ":")).encode()).hexdigest()


class DiscoveryLedger(Protocol):
    def append(self, event: DiscoveryEvent) -> bool: ...


class MongoDiscoveryLedger:
    """Explicit, independent Mongo sidecar; no index/schema migration of records."""

    def __init__(self, collection: Any):
        self.collection = collection

    def append(self, event: DiscoveryEvent) -> bool:
        result = self.collection.update_one(
            {"_id": event.event_id}, {"$setOnInsert": event.model_dump(mode="json")}, upsert=True
        )
        return result.upserted_id is not None

    def for_source(self, source_url: str) -> list[DiscoveryEvent]:
        rows = self.collection.find({"source_url": canonicalize_source_url(source_url)}, {"_id": 0})
        return [DiscoveryEvent.model_validate(row) for row in rows]


class StudyDiscovery:
    """Explicit shadow adapter, with one canonical capture owner.

    Only use with the existing canonical AI26 sink, not one sink per study.
    Existing records are not rewritten on discovery. Normal source revision
    updates remain the responsibility of the existing collector.
    """

    def __init__(
        self, config: DiscoveryConfig, records: RecordStore, ledger: DiscoveryLedger,
        *, capture_owner: str = "ai26",
    ):
        self.capture_owner = validate_project_id(capture_owner)
        self.config = config
        self.records = records
        self.ledger = ledger

    def observe(
        self,
        record: CanonicalRecord,
        *,
        study_id: str,
        source_id: str,
        capture_id: str,
        discovered_at: datetime,
    ) -> bool:
        if not self.config.enabled:
            return False
        study = self.config.source_for(study_id, source_id)
        if study is None:
            return False
        event = DiscoveryEvent(
            source_url=record.source_url,
            study_id=study_id,
            study_version=study.version,
            source_id=source_id,
            capture_id=capture_id,
            discovered_at=discovered_at,
        )
        # The existing sink handles capture/revision semantics. Repeated discovery
        # of an already stored URL must never publish another handoff.
        if not self.records.contains(event.source_url):
            if _routing_metadata(record, self.capture_owner)[0] != self.capture_owner:
                raise ValueError("new discovery captures require the configured physical route")
            self.records.upsert(record)
        return self.ledger.append(event)
