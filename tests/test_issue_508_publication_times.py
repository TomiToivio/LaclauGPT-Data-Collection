"""A stored statement without a date is present but unusable (#508).

The backfill kept the text and lost the publication date, so `analysis_eligibility()` refused every one of those
records — correctly, since a statement with no publication time cannot be placed in a period. These tests pin the
repair's rules: only a record that has no date is touched, the date is never invented, and the record says where
its date came from.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "backfill_publication_times", ROOT / "scripts" / "backfill_ai26_publication_times.py"
)
assert SPEC and SPEC.loader
module = importlib.util.module_from_spec(SPEC)
sys.modules["backfill_publication_times"] = module  # dataclasses resolve their module by name
SPEC.loader.exec_module(module)

URL = "https://vasemmisto.fi/statement/example/"
MANIFEST = {module.canonicalize_source_url(URL): {"date": "2026-08-27", "section": "Finland"}}


def record(**source) -> dict:
    return {"source_url": URL, "source": source, "provenance": []}


class TestDecide:
    def test_a_record_with_a_date_is_left_alone(self):
        decision = module.decide(record(created_at="2026-08-27T10:00:00+00:00"), MANIFEST)

        assert decision.status == "already_dated"

    def test_a_record_without_a_date_is_given_the_manifest_one(self):
        decision = module.decide(record(created_at=None), MANIFEST)

        assert decision.status == "would_set"
        assert decision.date == "2026-08-27"

    def test_a_target_with_no_manifest_date_is_reported_not_guessed(self):
        decision = module.decide(record(created_at=None), {})

        assert decision.status == "no_manifest_date"
        assert decision.date == ""

    def test_matching_ignores_a_trailing_slash(self):
        stored = {"source_url": URL.rstrip("/"), "source": {}, "provenance": []}

        assert module.decide(stored, MANIFEST).status == "would_set"


class TestApply:
    def test_the_record_says_the_date_was_transcribed(self):
        payload = module.apply_date(record(), "2026-08-27")

        assert payload["source.created_at"] == "2026-08-27T00:00:00+00:00"
        entry = payload["provenance"][-1]
        assert entry["metadata"]["publication_time_source"] == "issue_508_manifest"
        assert "not scraped" in entry["metadata"]["note"]

    def test_existing_provenance_is_kept(self):
        existing = record()
        existing["provenance"] = [{"stage": "collection", "metadata": {"machine": "custom"}}]

        payload = module.apply_date(existing, "2026-08-27")

        assert payload["provenance"][0]["stage"] == "collection"
        assert len(payload["provenance"]) == 2


class TestManifestLoading:
    def test_a_date_that_is_not_a_date_is_refused(self, tmp_path):
        manifest = tmp_path / "m.toml"
        manifest.write_text(
            '[[statement]]\nurl = "https://example.invalid/x"\ndate = "2026-13-45"\n',
            encoding="utf-8",
        )
        rows = module.load_manifest(str(manifest))

        with pytest.raises(ValueError):
            module.decide(
                {"source_url": "https://example.invalid/x", "source": {}, "provenance": []}, rows
            )
