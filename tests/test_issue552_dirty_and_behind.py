"""A dirty tree must not hide a deployment lag (#552).

During the twelve-cycle outage the guard reported one finding for the Laskin checkout:

    production checkout contains local changes

That was true, and it was also the *reason* nothing mentioned that HEAD was 20 commits behind
`origin/main`. An operator restoring the deleted probe would have believed the stage unblocked, and the
next cycle would have failed again for the second, unmentioned reason.

The fix reports both conditions in one finding. These tests build a real repository with a real
origin/main ref rather than asserting on the message format in the abstract.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from scripts.check_ai26_runtime import compare_checkout


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=True
    ).stdout


@pytest.fixture
def behind_and_dirty(tmp_path: Path) -> Path:
    repo = tmp_path / "checkout"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@example.org")
    git(repo, "config", "user.name", "T")
    (repo / "probe.py").write_text("x = 1\n", encoding="utf-8")
    git(repo, "add", "probe.py")
    git(repo, "commit", "-q", "-m", "base")
    base = git(repo, "rev-parse", "HEAD").strip()

    # one commit that only exists upstream
    (repo / "new.py").write_text("y = 2\n", encoding="utf-8")
    git(repo, "add", "new.py")
    git(repo, "commit", "-q", "-m", "upstream work")
    upstream = git(repo, "rev-parse", "HEAD").strip()
    git(repo, "update-ref", "refs/remotes/origin/main", upstream)
    # a real local origin, so the production path (fetch=True) can be exercised offline
    bare = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    git(repo, "remote", "add", "origin", str(bare))
    git(repo, "push", "-q", "origin", "main")
    git(repo, "reset", "-q", "--hard", base)

    # and a dirty path, exactly as the incident had
    (repo / "probe.py").unlink()
    return repo


def test_dirty_and_behind_are_reported_together(behind_and_dirty: Path):
    finding = compare_checkout("code", behind_and_dirty, fetch=False)

    assert finding.ok is False
    assert "behind origin/main" in finding.detail
    assert "uncommitted path" in finding.detail
    assert "probe.py" in finding.detail, "the finding should name the path an operator must restore"


def test_a_clean_checkout_at_origin_main_passes(tmp_path: Path):
    repo = tmp_path / "clean"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@example.org")
    git(repo, "config", "user.name", "T")
    (repo / "a.py").write_text("a = 1\n", encoding="utf-8")
    git(repo, "add", "a.py")
    git(repo, "commit", "-q", "-m", "base")
    head = git(repo, "rev-parse", "HEAD").strip()
    git(repo, "update-ref", "refs/remotes/origin/main", head)

    finding = compare_checkout("code", repo, fetch=False)

    assert finding.ok is True
    assert "== origin/main" in finding.detail


def test_dirty_alone_still_names_the_paths(behind_and_dirty: Path):
    """Same checkout fast-forwarded: one condition, still specific."""
    git(behind_and_dirty, "reset", "-q", "--hard", "refs/remotes/origin/main")
    (behind_and_dirty / "probe.py").unlink()

    finding = compare_checkout("code", behind_and_dirty, fetch=True)

    assert finding.ok is False
    assert "local changes" in finding.detail
    assert "probe.py" in finding.detail

def test_an_untracked_virtualenv_does_not_make_a_checkout_stale(behind_and_dirty: Path):
    """Issue #277 pins this: a checkout that merely contains its own .venv is not stale.

    The #552 fix must not undo it while making tracked deletions blocking.
    """
    git(behind_and_dirty, "reset", "-q", "--hard", "refs/remotes/origin/main")
    (behind_and_dirty / ".venv" / "bin").mkdir(parents=True)
    (behind_and_dirty / ".venv" / "bin" / "python").write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")

    finding = compare_checkout("code", behind_and_dirty, fetch=False)

    assert finding.ok is True
    assert "== origin/main" in finding.detail
    assert "untracked only" in finding.detail


def test_a_feature_branch_checkout_names_the_branch(tmp_path: Path):
    """#552: 'must be on main' alone did not say whether the tree was detached or parked
    on someone's feature branch — which is exactly how the stage went down at 07:10."""
    repo = tmp_path / "feature"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@example.org")
    git(repo, "config", "user.name", "T")
    (repo / "probe.py").write_text("x = 1\n", encoding="utf-8")
    git(repo, "add", "probe.py")
    git(repo, "commit", "-q", "-m", "base")
    bare = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    git(repo, "remote", "add", "origin", str(bare))
    git(repo, "push", "-q", "origin", "main")
    git(repo, "checkout", "-q", "-b", "feat/553-news-fi-sv")

    finding = compare_checkout("code (checkout)", repo, fetch=True)

    assert finding.ok is False
    assert "must be on main" in finding.detail
    assert "feat/553-news-fi-sv" in finding.detail
