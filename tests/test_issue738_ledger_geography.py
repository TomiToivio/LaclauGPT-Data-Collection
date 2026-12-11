"""Issue #738: the Finland column measures its own sparsity, not Finnish coverage.

The ledger's Finland cell is filled from `source.country`, which 33 620 of 33 737 records do not
carry. A zero in that cell therefore read as "nothing Finnish was collected" while 680 Finnish-language
records were captured the same day. These tests pin the two things that prevent the misreading:
language is reported beside geography, and the geography cell says so when it is not measuring
anything.
"""

from __future__ import annotations

from tools.collection_health import (
    COUNTRY_COVERAGE_THRESHOLD_PCT,
    arena_coverage,
    render_markdown,
)


def row(arena: str, records: int, country: str = "", language: str = "", last_24h: int = 0):
    return {"_id": {"arena": arena, "country": country, "language": language,
                    "source_type": "web"},
            "records": records, "last_24h": last_24h}


def by_arena(rows) -> dict:
    return {item["arena"]: item for item in arena_coverage(rows)}


def test_language_is_counted_beside_geography_never_derived_from_it():
    arenas = by_arena([row("parliamentary", 680, country="", language="fi")])
    parliamentary = arenas["parliamentary"]
    # The geography cell stays empty: language is not location.
    assert parliamentary["finland_records"] == 0
    assert parliamentary["fi_language_records"] == 680
    # ...but the Finnish activity is visible instead of reading as zero collection.
    assert parliamentary["fi_language_last_24h"] == 0


def test_swedish_language_is_counted_separately_from_finnish():
    arenas = by_arena([row("elites", 10, language="sv"), row("elites", 30, language="fi")])
    assert arenas["elites"]["fi_language_records"] == 30
    assert arenas["elites"]["sv_language_records"] == 10


def test_thin_country_stamping_marks_the_finland_column_unverified():
    # The measured production shape: 1 of 100 rows carries a country.
    arenas = by_arena([row("parliamentary", 1, country="FI"),
                       row("parliamentary", 99, country="", language="fi")])
    parliamentary = arenas["parliamentary"]
    assert parliamentary["country_coverage_pct"] == 1.0
    assert parliamentary["finland_verified"] is False


def test_country_stamping_above_the_threshold_is_reported_as_verified():
    arenas = by_arena([row("elites", 90, country="FI"), row("elites", 10, country="")])
    elites = arenas["elites"]
    assert elites["country_coverage_pct"] == 90.0
    assert elites["finland_verified"] is True


def test_a_foreign_country_is_known_geography_not_unknown():
    arenas = by_arena([row("elites", 60, country="SE"), row("elites", 40, country="")])
    elites = arenas["elites"]
    assert elites["known_country_records"] == 60
    assert elites["unknown_country_records"] == 40
    assert elites["finland_records"] == 0
    assert elites["country_coverage_pct"] == 60.0


def test_an_empty_arena_reports_zero_coverage_without_dividing_by_zero():
    arenas = by_arena([])
    for item in arenas.values():
        assert item["country_coverage_pct"] == 0.0
        assert item["finland_verified"] is False


def _report(arena_rows: list[dict]) -> dict:
    return {
        "generated_at": "2026-12-11T00:00:00+00:00", "host": "NooPunk",
        "corpus": {"ai26": {
            "present": True, "total": 100, "last_24h": 40, "newly_captured_24h": 40,
            "restamped_24h": 0, "handoff_ready_24h": 40, "newest_capture": None,
            "newest_age_hours": 1.0, "platforms": [], "handoff_gaps_24h": [],
            "arena_coverage": {
                "status": "measured", "arenas": arena_rows,
                "duplicate_urls": 0, "extra_records": 0,
                "limitations": [],
            },
        }},
        "codebook_revisions": {}, "backends": {}, "units": {}, "windows": {},
        "laskin": {}, "warnings": [],
    }


def test_the_ledger_shows_language_columns_and_marks_unverified_geography():
    arenas = arena_coverage([row("parliamentary", 1, country="FI"),
                             row("parliamentary", 99, country="", language="fi")])
    text = render_markdown(_report(arenas))
    assert "| fi lang |" in text and "| sv lang |" in text
    assert "1 (unverified)" in text
    assert "must not be read as Finnish coverage" in text
    assert f"threshold {COUNTRY_COVERAGE_THRESHOLD_PCT:.0f}%" in text


def test_the_ledger_says_geography_is_verified_when_it_is():
    arenas = arena_coverage([row("elites", 90, country="FI"), row("elites", 10, country="")])
    text = render_markdown(_report(arenas))
    assert "coverage above the reporting threshold" in text
    assert "(unverified)" not in text
