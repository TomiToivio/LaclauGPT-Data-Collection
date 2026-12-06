"""The live pilot's host rule (#581): NooPunk, or a host the operator names explicitly.

A local test run is legitimate, but it must be a recorded decision. An unnamed host is
refused; naming a *different* host is also refused, so the variable cannot be used as a
blanket switch.
"""

from __future__ import annotations

import socket
from pathlib import Path

import pytest

from collection.tiktok.config import Settings
from collection.tiktok.ingest import open_database


def settings() -> Settings:
    return Settings(
        dataset="ai26_tiktok_local",
        enabled=True,
        max_videos=5,
        accounts=("distilled_ai",),
        searches=("tekoäly",),
        hashtags=("tekoäly",),
        download=False,
        upload_to_allas=False,
        parallel_downloads=1,
        database="laclaugpt",
        collection="laclaugpt_data_collection",
        analysis_collection="laclaugpt_data_analysis",
        project="AI26",
        reason="test",
        staging_dir=Path("data/tiktok-staging"),
    )


@pytest.fixture
def host(monkeypatch):
    monkeypatch.setattr(socket, "gethostname", lambda: "lh6-725-37563")
    monkeypatch.delenv("LACLAUGPT_TIKTOK_ALLOW_HOST", raising=False)
    monkeypatch.delenv("LACLAUGPT_MONGODB_URI", raising=False)


def test_another_host_is_refused(host):
    with pytest.raises(SystemExit, match="restricted to NooPunk"):
        open_database(settings())


def test_naming_a_different_host_does_not_unlock_it(host, monkeypatch):
    monkeypatch.setenv("LACLAUGPT_TIKTOK_ALLOW_HOST", "some-other-machine")
    with pytest.raises(SystemExit, match="restricted to NooPunk"):
        open_database(settings())


def test_naming_this_host_passes_the_host_rule(host, monkeypatch):
    monkeypatch.setenv("LACLAUGPT_TIKTOK_ALLOW_HOST", "lh6-725-37563")
    # past the host rule, the next guard is the missing connection string
    with pytest.raises(SystemExit, match="LACLAUGPT_MONGODB_URI"):
        open_database(settings())


def test_noopunk_needs_no_variable(monkeypatch):
    monkeypatch.setattr(socket, "gethostname", lambda: "noopunk")
    monkeypatch.delenv("LACLAUGPT_TIKTOK_ALLOW_HOST", raising=False)
    monkeypatch.delenv("LACLAUGPT_MONGODB_URI", raising=False)
    with pytest.raises(SystemExit, match="LACLAUGPT_MONGODB_URI"):
        open_database(settings())
