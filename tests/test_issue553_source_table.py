"""The two news collectors must read the same five sources (#553).

`collectors/news.py` drives the hourly runner from manifest `news_profile` rows; `collectors/news_fi_sv.py`
drives its own two-hourly wrapper. They were written minutes apart by different sessions and originally
carried the five sources as separate literals — two tables, which drift silently: a selector corrected in
one leaves the other extracting navigation, and no test fails.

These tests are the guard. They compare the two modules against the shared table and against each other,
field by field, so the drift becomes a red test.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from laclaugpt_data_collection.collectors import news, news_fi_sv  # noqa: E402
from laclaugpt_data_collection.collectors.news_sources import ALIASES, NEWS_SOURCES  # noqa: E402


def test_the_table_covers_exactly_the_five_publishers() -> None:
    assert set(NEWS_SOURCES) == {"yle_fi", "yle_sv", "hs", "iltalehti", "ilta_sanomat"}


def test_each_collector_exposes_one_key_per_publisher() -> None:
    """One key per source: a duplicate key under an alias would poll the same feed twice."""
    assert len(news.PROFILES) == len(NEWS_SOURCES)
    assert len(news_fi_sv.SOURCE_RULES) == len(NEWS_SOURCES)


@pytest.mark.parametrize("canonical", sorted(NEWS_SOURCES))
def test_runner_profile_matches_the_table(canonical: str) -> None:
    rule = NEWS_SOURCES[canonical]
    language, keyword, selector, use_categories, domain = news.PROFILES[canonical]

    assert (language, keyword, selector, use_categories, domain) == (
        rule["language"],
        rule["keyword"],
        rule["selector"],
        rule["match_categories"],
        rule["domain"],
    )


@pytest.mark.parametrize("canonical", sorted(NEWS_SOURCES))
def test_standalone_rule_matches_the_table(canonical: str) -> None:
    rule = NEWS_SOURCES[canonical]
    alias = next((name for name, target in ALIASES.items() if target == canonical), canonical)
    standalone = news_fi_sv.SOURCE_RULES[alias]

    assert standalone["profile"] == canonical
    assert (
        standalone["language"],
        standalone["keyword"],
        standalone["container"],
        standalone["match_categories"],
    ) == (rule["language"], rule["keyword"], rule["selector"], rule["match_categories"])
    assert standalone["feed_url"] == rule["feed_url"]
    assert set(standalone["paywall_categories"]) == set(rule["paywall_markers"])  # type: ignore[arg-type]


class _Entry(dict):
    """A feed entry shaped like feedparser's: dict access plus a `tags` list."""

    def __init__(self, title: str, tags: list[str]) -> None:
        super().__init__(title=title, summary="", description="")
        self["tags"] = [{"term": tag} for tag in tags]


@pytest.mark.parametrize("canonical", sorted(NEWS_SOURCES))
def test_a_subscriber_marker_refuses_the_item_in_both_collectors(canonical: str) -> None:
    """The paywall decision must not live in one path only."""
    rule = NEWS_SOURCES[canonical]
    markers = list(rule["paywall_markers"])  # type: ignore[arg-type]
    if not markers:
        pytest.skip(f"{canonical} marks no paywall")

    entry = _Entry(title=str(rule["keyword"]), tags=markers)
    alias = next((name for name, target in ALIASES.items() if target == canonical), canonical)

    assert news.qualifies(entry, canonical) is False
    assert news_fi_sv.is_paywalled(news_fi_sv.SOURCE_RULES[alias], markers) is True


@pytest.mark.parametrize("canonical", sorted(NEWS_SOURCES))
def test_the_category_leg_applies_only_where_the_table_says_so(canonical: str) -> None:
    """Yle matches on categories; the others do not. Applied uniformly, three publishers widen."""
    rule = NEWS_SOURCES[canonical]
    entry = _Entry(title="Tavallinen otsikko", tags=[str(rule["keyword"])])
    alias = next((name for name, target in ALIASES.items() if target == canonical), canonical)

    expected = bool(rule["match_categories"])
    assert news.qualifies(entry, canonical) is expected
    assert (
        news_fi_sv.entry_qualifies(
            news_fi_sv.SOURCE_RULES[alias],
            title="Tavallinen otsikko",
            description="",
            categories=[str(rule["keyword"])],
        )
        is expected
    )
