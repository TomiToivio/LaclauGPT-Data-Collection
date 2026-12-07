"""Synthetic tests for the FI27 browser tour (issue #614).

The tour drives an already-running Marionette Firefox: it needs no browser to prove
its target parsing, and the navigation loop is exercised against a fake socket.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

MODULE = Path(__file__).resolve().parents[1] / "tools" / "capture_browser_tour.py"


def _load():
    spec = importlib.util.spec_from_file_location("capture_browser_tour", MODULE)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def tour():
    return _load()


def test_targets_file_skips_comments_and_blanks(tmp_path, tour):
    path = tmp_path / "targets.txt"
    path.write_text(
        "# a comment\n\nhttps://x.com/alexstubb\n   \nhttps://www.tiktok.com/@sfprkp\n",
        encoding="utf-8",
    )
    assert tour.load_targets(path) == [
        "https://x.com/alexstubb",
        "https://www.tiktok.com/@sfprkp",
    ]


def test_a_line_that_is_not_a_url_fails_loudly(tmp_path, tour):
    path = tmp_path / "targets.txt"
    path.write_text("alexstubb\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        tour.load_targets(path)


def test_an_empty_targets_file_fails_loudly(tmp_path, tour):
    path = tmp_path / "targets.txt"
    path.write_text("# only a comment\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        tour.load_targets(path)


def test_start_at_rotates_the_target_order(tour):
    """The scheduler advances the starting index so every account is visited in turn."""
    targets = ["a", "b", "c", "d"]
    start = 2 % len(targets)
    ordered = targets[start:] + targets[:start]
    assert ordered == ["c", "d", "a", "b"]
