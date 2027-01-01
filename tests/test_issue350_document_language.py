"""Issue #350: document language (`content.language`) is its own count.

A curated web record can carry the language of its text on the content section while the
source's own language and country stamps stay empty. The coverage view counted only
`source.language`, so that evidence was invisible. Document language is now counted in a
separately labelled column — beside geography and beside the source language, never
converted into either: a Finnish-language story about a non-Finnish actor is not a
Finnish-located source.
"""

from __future__ import annotations

from tools.collection_health import arena_coverage, render_markdown


def row(
    arena: str,
    records: int,
    country: str = "",
    language: str = "",
    doc_language: str = "",
    last_24h: int = 0,
    source_type: str = "web",
):
    return {
        "_id": {
            "arena": arena,
            "country": country,
            "language": language,
            "doc_language": doc_language,
            "source_type": source_type,
        },
        "records": records,
        "last_24h": last_24h,
    }


def by_arena(rows) -> dict:
    return {item["arena"]: item for item in arena_coverage(rows)}


def test_finnish_document_language_is_counted_and_geography_stays_unknown():
    # Synthetic Finnish-language story about a non-Finnish actor on a global-scope source:
    # content.language = fi, no source country, no source language.
    elites = by_arena([row("elites", 1, doc_language="fi", source_type="global")])["elites"]
    assert elites["fi_doc_language_records"] == 1
    assert elites["doc_language_known_records"] == 1
    assert elites["finland_records"] == 0
    assert elites["unknown_country_records"] == 1
    assert elites["fi_language_records"] == 0


def test_document_language_is_separate_from_source_language():
    parliamentary = by_arena([row("parliamentary", 5, language="fi", doc_language="en")])[
        "parliamentary"
    ]
    assert parliamentary["fi_language_records"] == 5
    assert parliamentary["fi_doc_language_records"] == 0
    assert parliamentary["sv_doc_language_records"] == 0
    assert parliamentary["doc_language_known_records"] == 5


def test_swedish_document_language_is_counted_beside_finnish():
    elites = by_arena(
        [row("elites", 3, doc_language="sv"), row("elites", 4, doc_language="fi")]
    )["elites"]
    assert elites["fi_doc_language_records"] == 4
    assert elites["sv_doc_language_records"] == 3
    assert elites["doc_language_known_records"] == 7


def test_a_document_language_never_fills_the_country_column():
    # 100 % of rows carry a document language but none carries a country: geography stays at 0 %.
    rows = [row("elites", 10, doc_language="fi", last_24h=10)]
    elites = by_arena(rows)["elites"]
    assert elites["fi_doc_language_records"] == 10
    assert elites["fi_doc_language_last_24h"] == 10
    assert elites["country_coverage_pct"] == 0.0
    assert elites["finland_verified"] is False


def _report(arena_rows: list[dict]) -> dict:
    return {
        "generated_at": "2027-01-01T00:00:00+00:00",
        "host": "NooPunk",
        "corpus": {
            "ai26": {
                "present": True,
                "total": 100,
                "last_24h": 40,
                "newly_captured_24h": 40,
                "restamped_24h": 0,
                "handoff_ready_24h": 40,
                "newest_capture": None,
                "newest_age_hours": 1.0,
                "platforms": [],
                "handoff_gaps_24h": [],
                "arena_coverage": {
                    "status": "measured",
                    "arenas": arena_rows,
                    "duplicate_urls": 0,
                    "extra_records": 0,
                    "limitations": [],
                },
            }
        },
        "codebook_revisions": {},
        "backends": {},
        "units": {},
        "windows": {},
        "laskin": {},
        "warnings": [],
    }


def test_the_ledger_has_document_language_columns():
    arenas = arena_coverage([row("elites", 1, doc_language="fi")])
    text = render_markdown(_report(arenas))
    assert "| doc fi | doc sv |" in text
    assert "| fi lang | sv lang |" in text
