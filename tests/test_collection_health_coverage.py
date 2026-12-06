"""Coverage reporting must expose absent and stale expected strata."""
from tools.collection_health import platform_coverage


def test_fi27_missing_browser_strata_visible():
    warnings = []
    rows = [{"platform": "rss", "records": 68, "last_24h": 68, "newest_capture": "now"}]
    result = platform_coverage("fi27", rows, warnings)
    assert {row["platform"]: row["state"] for row in result} == {
        "tiktok": "no_persisted_records", "instagram": "no_persisted_records",
        "x": "no_persisted_records", "rss": "fresh",
    }
    assert len(warnings) == 3


def test_stale_x_distinct_from_absent():
    warnings = []
    rows = [{"platform": "x", "records": 4, "last_24h": 0, "newest_capture": "old"}]
    result = platform_coverage("ai26", rows, warnings)
    assert result[0]["state"] == "no_capture_in_24h"
    assert result[1]["state"] == "no_persisted_records"
    assert len(warnings) == 2
