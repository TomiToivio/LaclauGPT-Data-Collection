"""The RSS window honours the codebook scope (#222). No network, no database."""
from __future__ import annotations

from laclaugpt_data_collection import server_runner
from laclaugpt_data_collection.codebook_scope import CodebookScope
from laclaugpt_data_collection.config import Settings


def _settings(tmp_path) -> Settings:
    return Settings(
        project_id="ai26",
        machine="laptop",
        execution="cli",
        browser="none",
        record_backend="csv",
        object_backend="filesystem",
        cache_backend="memory",
        data_root=tmp_path,
    )


def test_only_in_scope_feeds_are_polled(monkeypatch, tmp_path):
    feeds = [
        {"name": "eduskunta_feed", "arena": "parliamentary", "feed_url": "https://example.invalid/ed"},
        {"name": "labs_feed", "arena": "elites", "feed_url": "https://example.invalid/labs"},
    ]
    monkeypatch.setattr(server_runner, "load_feed_manifest", lambda _p: list(feeds))
    polled: dict[str, list[str]] = {}

    def fake_collect(feed_rows, **_kwargs):
        polled["names"] = [row["name"] for row in feed_rows]
        return [], []

    monkeypatch.setattr(server_runner, "collect_rss_records", fake_collect)
    from laclaugpt_data_collection import factory

    monkeypatch.setattr(factory, "build_record_store", lambda _s: object())

    scope = CodebookScope(
        codebook_id="ai26", version="2026-12-08", arenas=("parliamentary",), pause_other_arenas=True
    )
    result = server_runner.run_phase1_rss(
        _settings(tmp_path),
        study_config=tmp_path / "study.yaml",
        source_manifest=tmp_path / "sources.toml",
        codebook_scope=scope,
        max_feeds=5,
        per_feed_limit=1,
        limit=5,
    )
    assert polled["names"] == ["eduskunta_feed"]
    assert result["feeds_in_manifest"] == 1
