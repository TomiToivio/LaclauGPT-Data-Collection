"""A local-only capture host is not an empty source (#494).

The shared store cannot tell "this host never captured" from "this host captured into its own JSONL and
nothing uploaded it". These tests pin the measurement that separates them: identity matching through the
repository's own canonicalisation, counts only, and a gap expressed as a share of the host's corpus.
"""

from __future__ import annotations

import json
from pathlib import Path

from laclaugpt_data_collection.ai26_local_reconcile import (
    compare,
    load_local_identities,
    render_markdown,
    shared_identities,
)


def write_jsonl(directory: Path, records: list[dict]) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "x.jsonl"
    path.write_text("\n".join(json.dumps(record) for record in records) + "\n", encoding="utf-8")
    return path


class TestLocalSide:
    def test_identities_are_canonicalised_before_they_are_compared(self, tmp_path):
        write_jsonl(
            tmp_path,
            [
                {"source_url": "https://x.com/Example/status/123"},
                {"source_url": "https://twitter.com/Example/status/123"},
            ],
        )

        identities, lines = load_local_identities(tmp_path)

        assert lines == 2
        assert len(identities) == 1  # one post, two spellings

    def test_a_broken_line_is_skipped_rather_than_aborting_the_measurement(self, tmp_path):
        path = tmp_path / "x.jsonl"
        path.write_text('{"source_url": "https://x.com/a/status/1"}\nnot json\n', encoding="utf-8")

        identities, lines = load_local_identities(tmp_path)

        assert lines == 2
        assert len(identities) == 1

    def test_a_record_without_a_source_url_is_not_counted_as_an_identity(self, tmp_path):
        write_jsonl(tmp_path, [{"source_url": ""}, {"source_url": None}])

        identities, _lines = load_local_identities(tmp_path)

        assert identities == set()


class TestSharedSide:
    def test_only_the_requested_project_is_counted(self):
        records = [
            {"project_id": "ai26", "source_url": "https://x.com/a/status/1"},
            {"project_id": "ep24", "source_url": "https://x.com/b/status/2"},
        ]
        assert shared_identities(records, "ai26") == {"https://x.com/a/status/1"}


class TestReport:
    def test_the_gap_is_a_count_and_a_share_of_this_host(self):
        local = {"https://x.com/a/status/1", "https://x.com/b/status/2", "https://x.com/c/status/3"}
        shared = {"https://x.com/a/status/1"}

        report = compare(local, shared, local_lines=3, store="db/ai26__records")

        assert report["present_in_both"] == 1
        assert report["missing_from_shared"] == 2
        assert report["missing_share"] == round(2 / 3, 4)
        assert "66.7%" in render_markdown(report, "NooPunk")

    def test_a_fully_synced_host_reports_no_gap_and_no_advice(self):
        local = {"https://x.com/a/status/1"}
        report = compare(local, set(local), local_lines=1)

        assert report["missing_from_shared"] == 0
        assert "deliberate sync" not in render_markdown(report)

    def test_an_empty_local_corpus_does_not_divide_by_zero(self):
        report = compare(set(), {"https://x.com/a/status/1"})

        assert report["missing_share"] == 0.0
        assert report["shared_only"] == 1

    def test_the_report_carries_counts_not_record_content(self):
        local = {"https://x.com/someone/status/1"}
        rendered = render_markdown(compare(local, set(), local_lines=1), "NooPunk")

        assert "https://x.com" not in rendered
