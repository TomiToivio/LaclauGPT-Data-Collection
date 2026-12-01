"""Frozen shared v2 collection contract (issue #581)."""
from datetime import datetime, timezone
from hashlib import sha256
from typing import Any

FIELDS = frozenset("""
source_url source_id source_text source_type source_title source_author
source_published source_json source_file source_downloaded source_allas
source_insert source_update source_project source_reason source_processing
""".split())


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def validate(record: dict[str, Any]) -> None:
    if set(record) != FIELDS:
        raise ValueError("Exactly sixteen source fields are required")
    for field in ("source_url", "source_id", "source_type", "source_insert",
                  "source_update", "source_reason"):
        if not isinstance(record[field], str) or not record[field]:
            raise ValueError(field)
    for field in ("source_text", "source_title", "source_author",
                  "source_published", "source_file", "source_allas"):
        if record[field] is not None and not isinstance(record[field], str):
            raise ValueError(field)
    for field in ("source_downloaded", "source_processing"):
        if type(record[field]) is not bool:
            raise ValueError(field)
    if not isinstance(record["source_json"], dict):
        raise ValueError("source_json")
    projects = record["source_project"]
    if not isinstance(projects, list) or not all(isinstance(p, str) for p in projects):
        raise ValueError("source_project")
    if record["source_file"] is None:
        if not record["source_downloaded"] or record["source_allas"] is not None:
            raise ValueError("No-media state")
    elif record["source_downloaded"] != bool(record["source_allas"]):
        raise ValueError("Media state")
    if record["source_processing"] and not record["source_downloaded"]:
        raise ValueError("Cannot transfer unverified media")


def source_record(url: str, kind: str, reason: str, projects: list[str],
                  native_id: str | None = None, **optional: Any) -> dict[str, Any]:
    stamp = now()
    record = dict.fromkeys(FIELDS)
    record.update(source_url=url, source_id=native_id or sha256(url.encode()).hexdigest(),
                  source_type=kind, source_reason=reason, source_project=projects,
                  source_json={}, source_insert=stamp, source_update=stamp,
                  source_downloaded=True, source_processing=False)
    if not set(optional) <= FIELDS:
        raise ValueError("Extra metadata belongs in source_json")
    record.update(optional)
    validate(record)
    return record
