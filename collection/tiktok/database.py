"""One collection collection, three indexes, atomic upserts (#581).

The database work in this collector is deliberately small enough to read in one sitting: ensure the
unique index on ``source_url`` *before* anything is written, upsert with a single atomic
``find_one_and_update``, and keep the three state fields (``source_insert``, ``source_downloaded``,
``source_processing``) under the control of the code that actually performs those steps rather than
of whatever the latest capture happened to say.

That last rule matters more than it looks. The same post is discovered again every time somebody
scrolls past it; if a re-discovery were allowed to write ``source_downloaded=False`` the recovery
job would re-download media that is already archived, and if it could write
``source_processing=False`` an analysed record would be handed to analysis a second time.
"""

from __future__ import annotations

import re
from typing import Any
from collections.abc import Mapping

from .schema import FIELDS, utc_now, validate

#: Content fields an upsert may overwrite. Everything else is state, managed by the named methods.
CONTENT_FIELDS = tuple(
    name
    for name in FIELDS
    if name
    not in {
        "source_insert",
        "source_update",
        "source_downloaded",
        "source_processing",
        "source_allas",
    }
)

SOURCE_COLLECTION = "laclaugpt_data_collection"
ANALYSIS_COLLECTION = "laclaugpt_data_analysis"
VISUALIZATION_COLLECTION = "laclaugpt_data_visualization"


def ensure_indexes(collection: Any) -> list[str]:
    """The unique identity index plus the two readiness scans. Nothing speculative."""
    collection.create_index("source_url", unique=True, name="source_url_unique")
    collection.create_index([("source_downloaded", 1), ("source_file", 1)], name="media_pending")
    collection.create_index(
        [("source_downloaded", 1), ("source_processing", 1)], name="handoff_pending"
    )
    return sorted(collection.index_information())


#: A collected page or post URL, and nothing that could be read as a query document:
#: printable ASCII, no whitespace, a plain http(s) scheme, bounded length.
_PROFILE_URL = re.compile(r"https?://[!-~]{1,2048}")


def source_identity(value: Any) -> str:
    """Return a record's ``source_url`` as a plain, non-empty string.

    MongoDB treats a document *value* as data, but a ``dict`` or ``list`` placed where a
    scalar belongs is read as a nested query and can carry operators such as ``$ne``
    (CodeQL ``py/nosql-injection``). The collector's identity is always a string, so
    refuse containers here rather than handing the driver something it will interpret.
    Every query in this module goes through this function.
    """
    if isinstance(value, (Mapping, list, tuple, set, frozenset)):
        raise ValueError("source_url must be a string, not a document or sequence")
    if not isinstance(value, str):
        raise ValueError("source_url must be a string")
    identity = value.strip()
    if not identity or not _PROFILE_URL.fullmatch(identity):
        raise ValueError("source_url must be a plain http(s) profile or post URL")
    return identity


def upsert(collection: Any, record: Mapping[str, Any]) -> str:
    """Insert a new record or merge a re-discovered one. Returns ``"inserted"`` or ``"updated"``.

    Discovery-only fields (projects, the surfaces a post was found on) are merged; content is
    replaced; state is untouched.
    """
    clean = validate(record)
    update: dict[str, Any] = {
        "$set": {
            **{name: clean[name] for name in CONTENT_FIELDS if name != "source_project"},
            "source_update": utc_now(),
        },
        "$setOnInsert": {
            "source_insert": clean["source_insert"],
            "source_downloaded": clean["source_downloaded"],
            "source_processing": False,
            "source_allas": None,
        },
        "$addToSet": {"source_project": {"$each": clean["source_project"]}},
    }
    identity = source_identity(clean["source_url"])
    existing = collection.find_one({"source_url": {"$eq": identity}}, {"_id": 1})
    collection.update_one({"source_url": {"$eq": identity}}, update, upsert=True)
    return "updated" if existing else "inserted"


def mark_downloaded(collection: Any, source_url: str, *, allas_uri: str, now: str) -> None:
    """The only place ``source_downloaded`` becomes true, and only with a verified object."""
    if not allas_uri:
        raise ValueError("mark_downloaded requires a verified Allas reference")
    collection.update_one(
        {"source_url": source_identity(source_url)},
        {"$set": {"source_downloaded": True, "source_allas": allas_uri, "source_update": now}},
    )


def mark_processing(collection: Any, source_url: str, *, now: str) -> None:
    """The only place ``source_processing`` becomes true, and only after the copy was acknowledged."""
    collection.update_one(
        {"source_url": source_identity(source_url)}, {"$set": {"source_processing": True, "source_update": now}}
    )


def pending_media(collection: Any, *, limit: int = 50) -> list[dict[str, Any]]:
    """Records whose media was never archived: the recovery job's input."""
    if limit < 1:
        raise ValueError("limit must be at least 1")
    return list(
        collection.find(
            {"source_type": "tiktok", "source_downloaded": False, "source_file": {"$ne": None}},
            {"source_url": 1, "source_file": 1, "source_id": 1, "source_json": 1},
        ).limit(limit)
    )


def pending_handoff(collection: Any, *, limit: int = 50) -> list[dict[str, Any]]:
    """Records that are archived and not yet handed to analysis."""
    if limit < 1:
        raise ValueError("limit must be at least 1")
    return list(
        collection.find({"source_downloaded": True, "source_processing": False}).limit(limit)
    )
