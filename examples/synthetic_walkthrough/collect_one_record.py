"""Run one synthetic Collection record end to end, without any live service.

From the repository root:

    PYTHONPATH=src python examples/synthetic_walkthrough/collect_one_record.py

The entry is invented; every function called here is the function the real
collectors call. The steps are the same the researcher walkthrough
(docs/RESEARCHER_WALKTHROUGH.md) describes: map and validate one RSS entry,
deduplicate it, store it in the local SQLite store, and build the Analysis
handoff. A second, undated item shows an exclusion instead of hiding it.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from types import SimpleNamespace

from laclaugpt_data_collection.collectors.rss import _entry_to_record
from laclaugpt_data_collection.handoff import build_handoff
from laclaugpt_data_collection.normalize import dedup_key
from laclaugpt_data_collection.storage.local import SQLiteRecordStore

FEED_URL = "https://example.invalid/feed.xml"
RUN_ID = "synthetic-walkthrough"


def dated_entry() -> SimpleNamespace:
    """The item the walkthrough follows; the publish date makes it analysis-eligible."""
    return SimpleNamespace(
        link="https://example.invalid/news/ai-committee",
        title="City committee votes on AI advice rules",
        summary="A synthetic example of a local AI policy item.",
        published="Fri, 02 Jan 2027 08:15:00 +0000",
        id="example-item-1",
        author="Example Desk",
        content=[],
        source=None,
        language="en",
    )


def undated_entry() -> SimpleNamespace:
    """The same kind of item without a publication time: it must be visible as excluded."""
    entry = dated_entry()
    entry.link = "https://example.invalid/news/undated"
    entry.title = "Undated synthetic item"
    entry.summary = "No publication date."
    entry.published = ""
    entry.id = "example-item-2"
    return entry


def main() -> None:
    record = _entry_to_record(FEED_URL, dated_entry())
    assert record is not None
    provenance = record.collection_provenance
    print(f"acquired: platform={record.platform} language={record.language}")
    print(
        f"completeness: {provenance.metadata['text_completeness']} chars={provenance.metadata['text_chars']}"
    )
    print(f"timestamp: {record.timestamp}")
    print(f"dedup_key: {dedup_key(record)[0]} {dedup_key(record)[1]}")

    with tempfile.TemporaryDirectory() as tmp:
        store = SQLiteRecordStore(Path(tmp) / "store.sqlite3")
        first = store.upsert(record)
        duplicate = store.upsert(record)
        print(f"storage: first_insert={first} duplicate_insert={duplicate} rows={len(store.all())}")

    handoff = build_handoff(record.model_dump(mode="json"), project_id="ai26", run_id=RUN_ID)
    print(
        f"handoff: status={handoff['status']} reason={handoff['reason']} published_at={handoff['published_at']}"
    )

    excluded = _entry_to_record(FEED_URL, undated_entry())
    assert excluded is not None
    excluded_handoff = build_handoff(
        excluded.model_dump(mode="json"), project_id="ai26", run_id=RUN_ID
    )
    print(f"excluded: status={excluded_handoff['status']} reason={excluded_handoff['reason']}")


if __name__ == "__main__":
    main()
