"""Tests for the codebook scope filter (#222).

Synthetic manifest rows and synthetic codebooks: no MongoDB, no network, no study data.
"""
from __future__ import annotations

import textwrap

import pytest

from laclaugpt_data_collection.codebook_scope import (
    CodebookScope,
    load_scope,
    partition_rows,
    summary,
)


def _write(tmp_path, body: str):
    path = tmp_path / "codebook.yaml"
    path.write_text(textwrap.dedent(body), encoding="utf-8")
    return path


def test_load_scope_reads_arenas_and_the_pause_flag(tmp_path):
    path = _write(
        tmp_path,
        """
        codebook_id: ai26
        format_version: "1"
        version: "2026-12-08"
        title: Synthetic
        project: ai26
        scope:
          arenas: [parliamentary]
          pause_other_arenas: true
        entries: []
        """,
    )
    scope = load_scope(path)
    assert scope.codebook_id == "ai26"
    assert scope.arenas == ("parliamentary",)
    assert scope.pause_other_arenas is True


def test_missing_scope_means_every_arena(tmp_path):
    path = _write(
        tmp_path,
        """
        codebook_id: ai26
        format_version: "1"
        version: "2026-12-08"
        title: Synthetic
        project: ai26
        entries: []
        """,
    )
    assert load_scope(path).arenas == ("elites", "parliamentary", "grassroots")


def test_unknown_arena_is_refused(tmp_path):
    path = _write(
        tmp_path,
        """
        codebook_id: ai26
        format_version: "1"
        version: "2026-12-08"
        title: Synthetic
        project: ai26
        scope: {arenas: [electoral]}
        entries: []
        """,
    )
    with pytest.raises(ValueError):
        load_scope(path)


def test_partition_keeps_parliamentary_and_pauses_the_rest():
    scope = CodebookScope(
        codebook_id="ai26", version="v", arenas=("parliamentary",), pause_other_arenas=True
    )
    rows = [
        {"name": "eduskunta", "arena": "parliamentary"},
        {"name": "openai", "arena": "elites"},
        {"name": "protest_feed", "arena": "grassroots"},
        {"name": "unlabelled"},
    ]
    active, paused = partition_rows(rows, scope)
    assert [r["name"] for r in active] == ["eduskunta"]
    assert [r["name"] for r in paused] == ["openai", "protest_feed", "unlabelled"]


def test_pause_flag_off_reactivates_everything():
    scope = CodebookScope(
        codebook_id="ai26", version="v", arenas=("parliamentary",), pause_other_arenas=False
    )
    rows = [{"arena": "elites"}, {"arena": "grassroots"}, {}]
    active, paused = partition_rows(rows, scope)
    assert len(active) == 3 and paused == []


def test_no_scope_means_no_filtering():
    rows = [{"arena": "elites"}, {"arena": "parliamentary"}]
    active, paused = partition_rows(rows, None)
    assert active == rows and paused == []


def test_summary_reports_the_scope_and_counts():
    scope = CodebookScope(
        codebook_id="ai26", version="2026-12-08", arenas=("parliamentary",), pause_other_arenas=True
    )
    payload = summary(scope, active=3, paused=12)
    assert payload == {
        "codebook_id": "ai26",
        "version": "2026-12-08",
        "active_arenas": ["parliamentary"],
        "pause_other_arenas": True,
        "active_sources": 3,
        "paused_sources": 12,
    }
    assert summary(None, active=1, paused=0) is None
