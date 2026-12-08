"""Synthetic coverage checks for the consolidated AI26 monitor."""
from tools.collection_health import arena_coverage, platform_coverage


def test_ai26_missing_browser_strata_visible():
    warnings = []
    rows = [{"platform": "rss", "records": 68, "last_24h": 68, "newest_capture": "now"}]
    result = platform_coverage("ai26", rows, warnings)
    assert {row["platform"]: row["state"] for row in result} == {
        "tiktok": "no_persisted_records", "instagram": "no_persisted_records",
        "x": "no_persisted_records", "rss": "fresh", "eduskunta": "no_persisted_records",
    }
    assert len(warnings) == 4


def test_retired_fi27_has_no_expected_platforms():
    warnings = []
    assert platform_coverage("fi27", [], warnings) == []
    assert warnings == []


def test_stale_x_distinct_from_absent():
    warnings = []
    rows = [{"platform": "x", "records": 4, "last_24h": 0, "newest_capture": "old"}]
    result = platform_coverage("ai26", rows, warnings)
    assert result[0]["state"] == "no_capture_in_24h"
    assert result[1]["state"] == "no_persisted_records"
    assert len(warnings) == 5


def test_arena_coverage_counts_finland_only_from_explicit_country():
    rows = [
        {"_id": {"arena": "elites", "country": "FI"}, "records": 3, "last_24h": 1},
        {"_id": {"arena": "elites", "country": "US"}, "records": 4, "last_24h": 2},
        {"_id": {"arena": "grassroots", "language": "fi"}, "records": 2, "last_24h": 1},
        {"_id": {"arena": "", "country": "Finland"}, "records": 1, "last_24h": 1},
    ]
    result = {row["arena"]: row for row in arena_coverage(rows)}
    assert result["elites"]["global_records"] == 7
    assert result["elites"]["global_last_24h"] == 3
    assert result["elites"]["finland_records"] == 3
    assert result["grassroots"]["finland_records"] == 0
    assert result["grassroots"]["unknown_country_records"] == 2
    assert result["parliamentary"]["global_records"] == 0
    assert result["unattributed"]["finland_records"] == 1
