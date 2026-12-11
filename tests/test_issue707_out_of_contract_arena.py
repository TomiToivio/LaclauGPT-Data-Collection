"""Issue #707: an arena value outside the contract must be visible, not folded into `unattributed`.

`ai26-arenas-v1` defines `elites`, `grassroots` and `parliamentary`. Any other value — the 648
Finnish news records carried over from the FI27 merge with `arena: "media"`, and the 449 empty-string
values — landed in the `unattributed` row, so "we do not know this actor's arena" and "this source was
labelled with an arena nobody approved" were reported as the same number.

These tests use invented rows. They assert the ledger's behaviour, not any measured production count.
"""

from __future__ import annotations

from tools.collection_health import arena_coverage, out_of_contract_arenas, render_markdown


def row(arena: str, records: int, last_24h: int = 0):
    return {
        "_id": {"arena": arena, "country": "", "language": "", "source_type": "rss"},
        "records": records,
        "last_24h": last_24h,
    }


def test_contract_values_are_not_reported_as_out_of_contract():
    counts = out_of_contract_arenas(
        [row("elites", 3), row("grassroots", 2), row("parliamentary", 5)]
    )
    assert counts == {}


def test_an_unapproved_arena_is_counted_by_name():
    counts = out_of_contract_arenas([row("media", 648), row("elites", 10)])
    assert counts == {"media": 648}


def test_the_empty_string_arena_is_reported_separately_from_a_named_value():
    counts = out_of_contract_arenas([row("", 449), row("media", 12)])
    assert counts == {"media": 12, "": 449}


def test_out_of_contract_rows_still_count_towards_the_unattributed_totals():
    """Reporting them must not change the totals — it changes what a reader can tell apart."""
    arenas = {item["arena"]: item for item in arena_coverage([row("media", 100), row("", 50)])}
    assert arenas["unattributed"]["global_records"] == 150
    assert sum(item["global_records"] for item in arenas.values()) == 150


def _report(arenas_outside: dict[str, int]) -> dict:
    return {
        "generated_at": "2026-12-11T00:00:00+00:00",
        "host": "NooPunk",
        "corpus": {
            "ai26": {
                "present": True,
                "total": 10,
                "last_24h": 10,
                "newly_captured_24h": 10,
                "restamped_24h": 0,
                "handoff_ready_24h": 10,
                "newest_capture": None,
                "newest_age_hours": 1.0,
                "platforms": [],
                "handoff_gaps_24h": [],
                "arena_coverage": {
                    "status": "measured",
                    "arenas": arena_coverage([row("media", 100)]),
                    "out_of_contract_arenas": arenas_outside,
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


def test_the_ledger_names_the_unapproved_values_and_says_where_they_are_counted():
    text = render_markdown(_report({"media": 648, "": 449}))
    assert "Out-of-contract arena values" in text
    assert "`media`=648" in text
    assert "`<empty>`=449" in text
    assert "not in `ai26-arenas-v1`" in text


def test_a_clean_corpus_prints_no_such_line():
    text = render_markdown(_report({}))
    assert "Out-of-contract arena values" not in text
