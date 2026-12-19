"""Projection between the Collection canonical record and the shared MongoDB source-record schema (#774).

Two shapes exist in this project and they are not interchangeable:

* **The canonical record** (`models.CanonicalRecord`) — nested (`source`, `content`, `raw_capture`,
  `provenance`, ...), `source_url` is the identity, and it is what Collection writes and hands to Analysis.
* **The shared MongoDB source-record schema** (`LaclauGPT/schemas/mongodb_source_record_v1.json`, from #438) —
  flat `source_*` fields, BSON `date` types, and the shape historical imports and the legacy store use.

This module is a *projection*, not a migration. It converts a record into the flat schema for historical
compatibility (archive, import, interoperation with the old store) and back, without mutating the record and
without inventing values. It is the sibling of `analysis_schema_compat.py`, which does the same job for the
Analysis boundary, and it follows the same rules:

* unknown input fields are preserved under ``legacy["source_record"]`` rather than silently dropped;
* a value the schema requires but the record does not carry is a **failure**, not a default — an unknown
  publication date must not become "now", because a wrong date is worse than a refused export;
* no database is contacted, and nothing is written anywhere.

The required key set below mirrors the schema's ``required`` list. `tests/test_issue774_source_record_contract.py`
pins it against a vendored copy of that list, so a schema change upstream shows up as a failing test here
rather than as a silent mismatch at the storage boundary.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from .models import (
    CanonicalRecord,
    ContentSection,
    MediaReference,
    RawCaptureSection,
    SourceSection,
)

#: The ``required`` list of ``LaclauGPT/schemas/mongodb_source_record_v1.json`` (#438).
SOURCE_RECORD_REQUIRED: tuple[str, ...] = (
    "source_url",
    "source_project",
    "source_id",
    "source_type",
    "source_title",
    "source_text",
    "source_date",
    "source_multimodal_url",
    "source_multimodal_allas",
    "source_multimodal_downloaded",
    "source_author_name",
    "source_author_username",
    "source_author_description",
    "source_json",
    "source_added_date",
    "source_updated_date",
    "source_researcher_note",
)

#: Fields typed as BSON ``date`` by the schema. They must be ``datetime``, never strings.
DATE_FIELDS: tuple[str, ...] = ("source_date", "source_added_date", "source_updated_date")


class SourceRecordContractError(ValueError):
    """The record cannot be projected faithfully; refusing beats inventing a value."""


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _parse_moment(value: Any, *, field: str) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return _aware(value)
    if isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError as exc:  # fail closed: an unparseable date is not "now"
            raise SourceRecordContractError(f"{field}: unparseable timestamp {value!r}") from exc
        return _aware(parsed)
    raise SourceRecordContractError(f"{field}: unsupported timestamp type {type(value).__name__}")


def _first_media(media: list[MediaReference]) -> MediaReference | None:
    return media[0] if media else None


def _native_id(record: CanonicalRecord) -> str | None:
    """The platform-native id as a **string** — the schema allows string or null, never an int."""
    for key in ("id", "document_id", "video_id", "native_id"):
        candidate = record.source_native_ids.get(key)
        if candidate not in (None, ""):
            return str(candidate)
    for candidate in record.source_native_ids.values():
        if candidate not in (None, ""):
            return str(candidate)
    return None


def to_source_record(
    record: CanonicalRecord | dict[str, Any],
    *,
    project: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Project a canonical record into the flat shared schema (#438).

    ``project`` is required because the schema requires a non-empty ``source_project`` and the record does
    not carry one; it must be the study/project the collection belongs to. ``now`` stamps
    ``source_updated_date`` and defaults to the current UTC time.
    """
    if isinstance(record, dict):
        record = CanonicalRecord.model_validate(record)
    if not isinstance(project, str) or not project.strip():
        raise SourceRecordContractError(
            "project is required: the schema needs a non-empty source_project"
        )

    media = _first_media(record.content.media_references)
    published = (
        _parse_moment(record.source.created_at_iso, field="source.created_at_iso")
        or _parse_moment(record.source.created_at, field="source.created_at")
        or _parse_moment(record.source.collected_at, field="source.collected_at")
    )
    if published is None:
        raise SourceRecordContractError(
            "source_date is unknown: the schema requires a BSON date and an invented one would be wrong"
        )

    added = None
    for entry in record.provenance:
        added = _parse_moment(entry.created_at, field="provenance.created_at") or _parse_moment(
            entry.captured_at, field="provenance.captured_at"
        )
        if added is not None:
            break
    if added is None:
        added = published  # the record's own first observation is its addition time

    downloaded: bool | None = None
    if media is not None:
        downloaded = bool(media.local_ref or media.object_ref or media.checksum)

    payload = record.raw_capture.payload
    document = {
        "source_url": record.source_url,
        "source_project": project.strip(),
        "source_id": _native_id(record),
        "source_type": record.source.platform or record.source.source_type or None,
        "source_title": record.content.title,
        "source_text": record.content.text or None,
        "source_date": published,
        "source_multimodal_url": (media.url or media.ref) if media else None,
        "source_multimodal_allas": media.object_ref if media else None,
        "source_multimodal_downloaded": downloaded,
        "source_author_name": record.source.author_fullname or record.source.author or None,
        "source_author_username": record.source.author or None,
        "source_author_description": None,
        "source_json": payload if isinstance(payload, dict) else None,
        "source_added_date": added,
        "source_updated_date": _aware(now) if now is not None else datetime.now(UTC),
        "source_researcher_note": record.review.get("researcher_note") or None,
    }
    missing = [key for key in SOURCE_RECORD_REQUIRED if key not in document]
    if missing:  # defensive: the projection must cover the whole required set
        raise SourceRecordContractError(f"projection is missing required fields: {missing}")
    return document


def from_source_record(document: dict[str, Any]) -> CanonicalRecord:
    """Rebuild a canonical record from a flat shared-schema document (historical import).

    Unknown fields are kept verbatim under ``legacy["source_record"]`` so nothing is lost on the way in, and
    the projection can be reproduced later. ``source_url`` stays the identity, unchanged.
    """
    if not isinstance(document, dict):
        raise SourceRecordContractError("source record must be an object")
    url = document.get("source_url")
    if not isinstance(url, str) or not url.strip():
        raise SourceRecordContractError("source_url is required and must be a non-empty string")

    published = _parse_moment(document.get("source_date"), field="source_date")
    if published is None:
        raise SourceRecordContractError("source_date is required by the shared schema")

    native: dict[str, str] = {}
    if document.get("source_id") not in (None, ""):
        native["native_id"] = str(document["source_id"])
    media: list[MediaReference] = []
    media_url = document.get("source_multimodal_url")
    allas = document.get("source_multimodal_allas")
    if media_url or allas:
        media.append(
            MediaReference(
                ref=str(allas or media_url or ""),
                url=str(media_url or ""),
                object_ref=str(allas or ""),
                local_ref="" if allas else str(media_url or ""),
            )
        )

    note = document.get("source_researcher_note")
    unknown = {key: value for key, value in document.items() if key not in SOURCE_RECORD_REQUIRED}

    return CanonicalRecord(
        source_url=url,
        source_native_ids=native,
        raw_capture=RawCaptureSection(payload=document.get("source_json")),
        source=SourceSection(
            platform=str(document.get("source_type") or ""),
            author=str(document.get("source_author_username") or ""),
            author_fullname=str(document.get("source_author_name") or ""),
            created_at_iso=published.isoformat(),
            collection_method="legacy-source-record",
        ),
        content=ContentSection(
            title=document.get("source_title"), text=str(document.get("source_text") or "")
        ),
        review={"researcher_note": note} if isinstance(note, str) and note else {},
        legacy={"source_record": unknown or None},
    )
