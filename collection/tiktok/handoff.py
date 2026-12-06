"""Collection → Analysis, crash-safe and idempotent (#581).

The order is the whole design: copy first, flag second. A crash in between leaves the source record
saying ``source_processing = false`` with a complete analysis copy — the next run re-copies the same
document (an upsert by ``source_url``, so nothing is duplicated) and then sets the flag. The reverse
order would leave a record that claims to have been handed off with no analysis copy behind it, and
no way to tell the difference from the logs.

The original record is never deleted: collection is the provenance of the fact that this content was
seen, at this surface, for this reason.
"""

from __future__ import annotations

from typing import Any

from . import database
from .schema import utc_now, validate


def copy_to_analysis(collection: Any, analysis: Any, *, limit: int = 50) -> dict[str, int]:
    """Hand off every archived, not-yet-flagged record. Returns counts, never guesses."""
    analysis.create_index("source_url", unique=True, name="source_url_unique")
    copied = flagged = 0
    for record in database.pending_handoff(collection, limit=limit):
        # `_id` is Mongo's identity for *this* collection. Carrying it across would either collide with
        # a different document's id or try to change an immutable field; the analysis side gets its own.
        payload = validate({key: value for key, value in record.items() if key != "_id"})
        # The original signed download URL is operational data, not analysis input.
        if payload["source_file"] is not None:
            payload["source_file"] = payload["source_allas"]
        result = analysis.update_one(
            {"source_url": payload["source_url"]},
            {"$setOnInsert": payload},
            upsert=True,
        )
        if not result.acknowledged:
            continue
        # Acknowledged by the server, so the flag is now a fact rather than an intention.
        database.mark_processing(collection, record["source_url"], now=utc_now())
        copied += 1
        flagged += 1
    return {
        "copied": copied,
        "flagged": flagged,
        "pending": len(
            list(collection.find({"source_downloaded": True, "source_processing": False}))
        ),
    }
