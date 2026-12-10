"""Synthetic coverage checks for the consolidated AI26 monitor."""
from datetime import datetime, timezone

from tools.collection_health import arena_coverage, measure_arena_coverage, platform_coverage


def test_ai26_missing_browser_strata_visible():
    warnings = []
    rows = [{"platform": "rss", "records": 68, "last_24h": 68, "newest_capture": "now"}]
    result = platform_coverage("ai26", rows, warnings)
    assert {row["platform"]: row["state"] for row in result} == {
        "tiktok": "no_persisted_records", "instagram": "no_persisted_records",
        "x": "no_persisted_records", "rss": "fresh", "web": "no_persisted_records",
    }
    # A fresh source with zero analysis-ready records is a coverage gap, not volume (#706).
    assert any("0 analysis-ready" in w for w in warnings)
    assert len(warnings) == 5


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


def test_measured_coverage_returns_aggregate_duplicates_not_identifiers():
    class FakeCollection:
        def aggregate(self, pipeline, *, allowDiskUse):
            assert allowDiskUse
            if "$addFields" in pipeline[0]:
                return [{
                    "_id": {
                        "arena": "parliamentary", "country": "FI",
                        "source_type": "parliamentary_speech", "language": "fi",
                    },
                    "records": 3, "last_24h": 2,
                }]
            assert pipeline[-1]["$group"]["_id"] is None
            return [{"_id": None, "duplicate_urls": 1, "extra_records": 2}]

    result = measure_arena_coverage(FakeCollection(), {}, datetime.now(timezone.utc))
    assert result["status"] == "measured"
    assert result["duplicate_urls"] == 1
    assert result["extra_records"] == 2
    assert result["source_yield"] == [{
        "arena": "parliamentary", "geography": "Finland", "language": "fi",
        "source_type": "parliamentary_speech", "records": 3, "last_24h": 2,
    }]
