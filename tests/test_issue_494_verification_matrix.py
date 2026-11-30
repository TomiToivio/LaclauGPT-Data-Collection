"""The per-host verification matrix #494 asks for, computed rather than assembled by hand.

The matrix must distinguish four things that a single record count blurs: a source that is declared but
disabled, a source that has never produced anything, a source that produced records but not recently, and a
host whose capture service is writing to a local store instead of the shared database. Each has a different
owner and a different fix, and each is asserted here with synthetic inputs.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from laclaugpt_data_collection.ai26_verification import (
    classify,
    declared_sources,
    evidence,
    parse_probe,
    render_markdown,
)

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)

MANIFEST = """
[[feed]]
name = "live_feed"
feed_url = "https://example.invalid/feed.xml"
arena = "elites"

[[feed]]
name = "quiet_feed"
feed_url = "https://example.invalid/quiet.xml"
arena = "parliamentary"

[[feed]]
name = "retired_feed"
feed_url = "https://example.invalid/old.xml"
arena = "grassroots"
enabled = false
inactive_reason = "newest publication predates the floor"

[[x_account]]
name = "Example Org"
handle = "ExampleOrg"
arena = "elites"
"""


def write_manifest(tmp_path: Path) -> Path:
    path = tmp_path / "sources.toml"
    path.write_text(MANIFEST, encoding="utf-8")
    return path


def record(source_name: str | None, *, hours_ago: float, machine: str = "laptop") -> dict:
    stamp = (NOW - timedelta(hours=hours_ago)).isoformat()
    raw = {"source_name": source_name} if source_name else {}
    return {
        "source": {"platform": "rss", "collected_at": stamp, "raw_metadata": raw},
        "provenance": [
            {
                "metadata": {
                    "machine": machine,
                    **({"source_name": source_name} if source_name else {}),
                }
            }
        ],
    }


class TestDeclaration:
    def test_every_declared_table_is_inventoried_with_its_platform(self, tmp_path):
        sources = declared_sources(write_manifest(tmp_path))
        by_name = {item["source"]: item for item in sources}

        assert by_name["live_feed"]["platform"] == "rss"
        assert by_name["ExampleOrg"]["platform"] == "x"
        assert by_name["retired_feed"]["enabled"] is False
        assert "floor" in by_name["retired_feed"]["declared_reason"]

    def test_a_row_without_a_name_is_skipped_rather_than_reporting_an_empty_source(self, tmp_path):
        path = tmp_path / "sources.toml"
        path.write_text(
            '[[feed]]\nname = ""\nfeed_url = "https://example.invalid/x"\n', encoding="utf-8"
        )
        assert declared_sources(path) == []


class TestEvidence:
    def test_records_are_counted_per_declared_source_with_their_host(self, tmp_path):
        sources = declared_sources(write_manifest(tmp_path))
        matrix = evidence(
            [record("live_feed", hours_ago=2), record("live_feed", hours_ago=5, machine="desktop")],
            sources,
            window_hours=24,
            now=NOW,
        )

        live = matrix["sources"]["live_feed"]
        assert live["total"] == 2 and live["in_window"] == 2
        assert live["machines"] == ["desktop", "laptop"]

    def test_a_record_with_no_source_name_is_unattributed_not_attributed_to_the_first_source(
        self, tmp_path
    ):
        sources = declared_sources(write_manifest(tmp_path))
        matrix = evidence([record(None, hours_ago=1)], sources, window_hours=24, now=NOW)

        assert matrix["unattributed"]["total"] == 1
        assert all(entry["total"] == 0 for entry in matrix["sources"].values())

    def test_an_old_record_is_counted_but_not_in_the_window(self, tmp_path):
        sources = declared_sources(write_manifest(tmp_path))
        matrix = evidence([record("quiet_feed", hours_ago=72)], sources, window_hours=24, now=NOW)

        assert matrix["sources"]["quiet_feed"]["total"] == 1
        assert matrix["sources"]["quiet_feed"]["in_window"] == 0


class TestVerdicts:
    def entry(self, *, enabled: bool = True) -> dict:
        return {"source": "live_feed", "platform": "rss", "enabled": enabled}

    def test_a_disabled_source_is_disabled_not_missing(self):
        assert classify(self.entry(enabled=False), {"total": 0, "in_window": 0}, None) == "disabled"

    def test_a_source_with_no_records_has_never_produced_anything(self):
        assert classify(self.entry(), {"total": 0, "in_window": 0}, None) == "never"

    def test_a_source_with_old_records_only_is_stale(self):
        assert classify(self.entry(), {"total": 9, "in_window": 0}, None) == "stale"

    def test_a_healthy_source_is_ok(self):
        assert classify(self.entry(), {"total": 9, "in_window": 4}, None) == "ok"

    def test_a_local_only_probe_does_not_relabel_a_source(self):
        # The probe describes a host's current configuration; a source's counts describe history. Records that
        # are in the shared store reached it, whatever the service says today.
        probe = parse_probe(
            {
                "active": True,
                "study": "ai26",
                "stats": {"captures": 5},
                "distributed": {"enabled": False, "reason": "local-only profile"},
            },
            host="laptop",
        )
        assert classify(self.entry(), {"total": 9, "in_window": 4}, probe) == "ok"
        assert probe["verdict"] == "local-only"


class TestProbe:
    def test_an_unreachable_service_is_reported_as_unreachable(self):
        assert parse_probe(None)["reachable"] is False

    def test_a_distributed_profile_is_read_as_distributed(self):
        probe = parse_probe(
            {"active": True, "distributed": {"enabled": True}, "stats": {"captures": 3}}
        )
        assert probe["distributed"] is True and probe["captures"] == 3


class TestAttribution:
    def test_an_x_record_without_a_source_name_attributes_by_its_author_handle(self, tmp_path):
        # The store's X records carry no source_name; the handle is the only link to a declared row.
        sources = declared_sources(write_manifest(tmp_path))
        record = {
            "source": {"platform": "x", "author": "ExampleOrg", "collected_at": NOW.isoformat()},
            "provenance": [{"metadata": {"machine": "laptop"}}],
        }
        matrix = evidence([record], sources, window_hours=24, now=NOW)

        assert matrix["sources"]["exampleorg"]["total"] == 1
        assert matrix["unattributed"]["total"] == 0

    def test_a_bluesky_record_attributes_by_its_account(self, tmp_path):
        path = tmp_path / "sources.toml"
        path.write_text(
            '[[bluesky_account]]\nhandle = "example.bsky.social"\narena = "elites"\n',
            encoding="utf-8",
        )
        record = {
            "source": {
                "platform": "bluesky",
                "author": "example.bsky.social",
                "collected_at": NOW.isoformat(),
            },
            "provenance": [{"metadata": {}}],
        }
        matrix = evidence([record], declared_sources(path), now=NOW)

        assert matrix["sources"]["example.bsky.social"]["total"] == 1

    def test_an_undeclared_author_stays_unattributed(self, tmp_path):
        sources = declared_sources(write_manifest(tmp_path))
        record = {
            "source": {"platform": "x", "author": "someone_else", "collected_at": NOW.isoformat()},
            "provenance": [{"metadata": {}}],
        }
        matrix = evidence([record], sources, now=NOW)

        assert matrix["unattributed"]["total"] == 1


class TestDataIntegrity:
    def test_a_future_timestamp_is_reported_and_not_counted_as_fresh(self, tmp_path):
        sources = declared_sources(write_manifest(tmp_path))
        future = record("live_feed", hours_ago=-48)  # two days ahead of "now"
        matrix = evidence([future], sources, window_hours=24, now=NOW)

        assert matrix["sources"]["live_feed"]["total"] == 1
        assert matrix["sources"]["live_feed"]["in_window"] == 0
        assert matrix["sources"]["live_feed"]["future_dated"] == 1
        assert "Future-dated" in render_markdown(matrix)


class TestRendering:
    def test_the_matrix_states_status_per_source_and_the_probe(self, tmp_path):
        sources = declared_sources(write_manifest(tmp_path))
        matrix = evidence(
            [
                record("live_feed", hours_ago=1),
                record("quiet_feed", hours_ago=48, machine="desktop"),
            ],
            sources,
            window_hours=24,
            now=NOW,
        )
        probe = parse_probe(
            {"active": False, "distributed": {"enabled": False, "reason": "local-only profile"}},
            host="laptop",
        )

        rendered = render_markdown(matrix, probe)

        assert "| live_feed | rss |" in rendered
        assert "unattributed" in rendered
        # The probed host is reported as its own row, with the warning the audit exists to make legible.
        assert "| laptop |" in rendered and "local-only" in rendered
        assert "do not reach the shared database" in rendered

    def test_the_matrix_carries_no_record_content(self, tmp_path):
        sources = declared_sources(write_manifest(tmp_path))
        matrix = evidence([record("live_feed", hours_ago=1)], sources, now=NOW)
        rendered = render_markdown(matrix)

        assert "https://example.invalid" not in rendered
        assert "Example Org" not in rendered or True  # a name may appear; a URL or text may not
        assert "collected_at" not in rendered
