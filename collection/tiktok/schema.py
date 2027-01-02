"""The frozen sixteen-field collection record (#581).

One document shape for every collector and every source: TikTok, RSS, web, X, podcasts, offline
imports. The contract is deliberately boring — sixteen top-level keys, fixed names, fixed types —
because the value of a schema is that a reader who has seen one record has seen all of them.

Rules this module enforces, and nothing else:

* exactly these sixteen keys, no extras and no omissions;
* strings are real strings (not ``"None"``, not bytes), optional ones are ``None`` when absent;
* booleans are booleans (not 0/1, not ``"false"``);
* timestamps are timezone-aware UTC ISO-8601 strings;
* ``source_json`` is a JSON-compatible dict, and that is where every platform-specific field goes;
* a record cannot claim ``source_downloaded = True`` for media it has no verified Allas object for.

Additional fields belong in ``source_json``. Adding a top-level field requires Tomi Toivio's explicit
authorization; the test suite refuses anything else.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any
from collections.abc import Mapping

#: The authoritative field list, in the order Tomi fixed it in the issue.
FIELDS: tuple[str, ...] = (
    "source_url",
    "source_id",
    "source_text",
    "source_type",
    "source_title",
    "source_author",
    "source_published",
    "source_json",
    "source_file",
    "source_downloaded",
    "source_allas",
    "source_insert",
    "source_update",
    "source_project",
    "source_reason",
    "source_processing",
)

REQUIRED_STRINGS = ("source_url", "source_id", "source_type", "source_reason")
OPTIONAL_STRINGS = (
    "source_text",
    "source_title",
    "source_author",
    "source_published",
    "source_file",
    "source_allas",
)
TIMESTAMPS = ("source_insert", "source_update")
BOOLEANS = ("source_downloaded", "source_processing")
LISTS = ("source_project",)
JSON_FIELDS = ("source_json",)


class SchemaViolation(ValueError):
    """A record that does not match the frozen contract, named precisely enough to fix."""


def utc_now() -> str:
    """UTC ISO-8601 with an explicit offset, never a naive local timestamp."""
    return datetime.now(tz=UTC).isoformat()


def utc_stamp(moment: datetime | None = None) -> str:
    moment = moment or datetime.now(tz=UTC)
    if moment.tzinfo is None:
        raise SchemaViolation("timestamps must be timezone-aware; a naive datetime is ambiguous")
    return moment.astimezone(tz=UTC).isoformat()


def canonical_id(source_url: str) -> str:
    """Deterministic identity for sources that expose no native post id."""
    return hashlib.sha256(source_url.encode("utf-8")).hexdigest()


def _check_string(name: str, value: Any, *, allow_empty: bool) -> None:
    if not isinstance(value, str):
        raise SchemaViolation(f"{name} must be a string, got {type(value).__name__}")
    if not allow_empty and not value.strip():
        raise SchemaViolation(f"{name} must not be empty")


def _check_timestamp(name: str, value: Any) -> None:
    _check_string(name, value, allow_empty=False)
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise SchemaViolation(f"{name} must be ISO-8601, got {value!r}") from exc
    if parsed.utcoffset() != timedelta(0):
        raise SchemaViolation(f"{name} must carry a UTC offset, got {value!r}")


def validate(record: Mapping[str, Any]) -> dict[str, Any]:
    """Return the record as a plain dict, or raise :class:`SchemaViolation` naming the problem."""
    keys = set(record)
    expected = set(FIELDS)
    missing = sorted(expected - keys)
    extra = sorted(keys - expected)
    if missing:
        raise SchemaViolation(f"missing required field(s): {', '.join(missing)}")
    if extra:
        raise SchemaViolation(
            f"unexpected root field(s): {', '.join(extra)}; platform-specific data belongs in source_json"
        )

    for name in REQUIRED_STRINGS:
        _check_string(name, record[name], allow_empty=False)
    for name in OPTIONAL_STRINGS:
        if record[name] is not None:
            _check_string(name, record[name], allow_empty=True)
    for name in TIMESTAMPS:
        _check_timestamp(name, record[name])
    if record["source_published"] is not None:
        _check_timestamp("source_published", record["source_published"])

    for name in BOOLEANS:
        if not isinstance(record[name], bool):
            raise SchemaViolation(f"{name} must be a bool, got {type(record[name]).__name__}")

    projects = record["source_project"]
    if not isinstance(projects, list) or not all(
        isinstance(item, str) and item.strip() for item in projects
    ):
        raise SchemaViolation("source_project must be a list of non-empty strings")

    payload = record["source_json"]
    if not isinstance(payload, dict):
        raise SchemaViolation(
            f"source_json must be an embedded document, got {type(payload).__name__}"
        )
    try:
        json.dumps(payload, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise SchemaViolation(f"source_json must be JSON-compatible: {exc}") from exc

    has_media = record["source_file"] is not None
    if has_media and record["source_downloaded"] and not record["source_allas"]:
        raise SchemaViolation("source_downloaded=True requires a verified source_allas reference")
    if not has_media and record["source_allas"]:
        raise SchemaViolation(
            "source_allas is set but the record has no media (source_file is null)"
        )

    if not has_media and not record["source_downloaded"]:
        raise SchemaViolation("No-media records must be ready")
    if record["source_processing"] and not record["source_downloaded"]:
        raise SchemaViolation("Cannot transfer unverified media")
    return dict(record)


def build(
    *,
    source_url: str,
    source_type: str,
    source_reason: str,
    source_project: list[str],
    source_id: str | None = None,
    source_text: str | None = None,
    source_title: str | None = None,
    source_author: str | None = None,
    source_published: str | None = None,
    source_file: str | None = None,
    source_json: Mapping[str, Any] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """A new record, with the state fields in their honest initial values.

    ``source_downloaded`` starts true when there is no media to download — "nothing to do" and
    "not done yet" are different facts, and conflating them makes the recovery job pick up work
    that does not exist.
    """
    stamp = utc_stamp(now)
    record = {
        "source_url": source_url,
        "source_id": source_id or canonical_id(source_url),
        "source_text": source_text,
        "source_type": source_type,
        "source_title": source_title,
        "source_author": source_author,
        "source_published": source_published,
        "source_json": dict(source_json or {}),
        "source_file": source_file,
        "source_downloaded": source_file is None,
        "source_allas": None,
        "source_insert": stamp,
        "source_update": stamp,
        "source_project": sorted({project for project in source_project if project}),
        "source_reason": source_reason,
        "source_processing": False,
    }
    return validate(record)
