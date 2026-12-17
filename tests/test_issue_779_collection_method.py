"""#779: collectors stamp the observed acquisition route into ``source.collection_method``.

The four families measured empty on the live AI26 store after #763 — rss, web,
openalex, mastodon — because their collectors reached storage without stamping
the route, while ``news_fi_sv``, the browser path, arxiv and bluesky already did.
A route may only be stamped where it is observed (the collector knows how it
fetched); a collector that does not know leaves the field empty, and historical
blanks stay blank (no backfill, no migration).

These tests pin the stamp at the collector boundary and prove one round trip
through the store write/read path.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from laclaugpt_data_collection.collectors.eduskunta import speech_record
from laclaugpt_data_collection.collectors.mastodon import map_status
from laclaugpt_data_collection.collectors.openalex import map_work
from laclaugpt_data_collection.collectors.rss import _entry_to_record
from laclaugpt_data_collection.storage.local import SQLiteRecordStore


def _feed_entry() -> SimpleNamespace:
    return SimpleNamespace(
        link="https://example.invalid/posts/1",
        title="RSS route is observed",
        summary="Synthetic RSS item for the collection-method stamp test.",
        published="2026-12-15T08:00:00Z",
        updated="",
        id="tag:example.invalid,2026:post-1",
        author="Test Author",
        content=[],
        source=None,
        language="en",
    )


def test_rss_entry_stamps_collection_method() -> None:
    record = _entry_to_record(
        "https://example.invalid/feed.xml",
        _feed_entry(),
        feed_language="en",
    )
    assert record is not None
    assert record.source.platform == "rss"
    assert record.source.collection_method == "rss"


def test_openalex_work_stamps_collection_method() -> None:
    work = {
        "id": "https://openalex.org/W779",
        "doi": "https://doi.org/10.1234/779",
        "title": "Collection-method stamps in scholarly harvesters",
        "publication_date": "2026-12-01",
        "publication_year": 2026,
        "type": "article",
        "language": "en",
        "authorships": [{"author": {"display_name": "A. Researcher"}}],
        "abstract_inverted_index": {"Route": [0], "observed": [1]},
        "primary_location": None,
        "open_access": None,
    }
    record = map_work(work)
    assert record is not None
    assert record.source.platform == "openalex"
    assert record.source.collection_method == "openalex"


def test_mastodon_status_stamps_collection_method() -> None:
    status = {
        "id": "100",
        "url": "https://example.invalid/@researcher/100",
        "account": {"acct": "researcher", "id": "42", "display_name": ""},
        "content": "<p>Synthetic status</p>",
        "created_at": "2026-12-15T09:00:00Z",
        "language": "en",
    }
    record = map_status(status, instance_url="https://example.invalid")
    assert record.source.platform == "mastodon"
    assert record.source.collection_method == "mastodon"


def test_eduskunta_speech_stamps_http() -> None:
    item = {
        "id": "PUH 123",
        "type": "Puheenvuoro",
        "puheenvuoro": {
            "id": "PUH 123",
            "puheenvuoro": "Synthetic parliamentary speech text for stamp test.",
            "puhuja": {"etunimi": "Test", "sukunimi": "Speaker"},
            "aloitushetki": "2026-12-01T10:00:00Z",
        },
    }
    record = speech_record(item, query="tekoäly")
    assert record.source.platform == "web"
    assert record.source.collection_method == "http"


def test_store_roundtrip_preserves_collection_method(tmp_path: Path) -> None:
    """The stamp survives the store write/read path (#779 acceptance)."""
    store = SQLiteRecordStore(tmp_path / "issue779.sqlite3")
    record = _entry_to_record(
        "https://example.invalid/feed.xml",
        _feed_entry(),
        feed_language="en",
    )
    assert record is not None
    store.upsert(record)
    restored = store.get(record.source_url)
    assert restored is not None
    assert restored.source.platform == "rss"
    assert restored.source.collection_method == "rss"