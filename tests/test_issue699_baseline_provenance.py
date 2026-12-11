"""Issue #699: a drift report must say which baseline it trusted.

The measured failure was not in the sources: the checker compared the deployed manifest against a
working-tree copy in a checkout **196 commits behind** `origin/main`, where the file is not even
tracked on current `main`. The "removed" feeds had been audited months earlier and the "added" source
had since been merged, so the report described a checkout rather than the plan.

`baseline_provenance()` records the baseline's commit, its distance from `origin/main`, and whether
`origin/main` tracks the file at all. The tests drive git through an injected runner, so they assert the
classification without depending on this machine's repositories.
"""

from __future__ import annotations

from pathlib import Path

from laclaugpt_data_collection.manifest_drift import baseline_provenance


def fake_git(answers: dict[tuple[str, ...], tuple[int, str]]):
    def run(argv: list[str]) -> tuple[int, str]:
        # argv = ["git", "-C", <dir>, *args]
        return answers.get(tuple(argv[3:]), (1, ""))

    return run


def test_a_current_baseline_is_reported_as_current(tmp_path: Path) -> None:
    tracked = tmp_path / "configs" / "ai26.sources.toml"
    tracked.parent.mkdir(parents=True)
    tracked.write_text("[feed]\n", encoding="utf-8")
    run = fake_git(
        {
            ("rev-parse", "--show-toplevel"): (0, str(tmp_path)),
            ("rev-parse", "--short", "HEAD"): (0, "abc1234"),
            ("rev-list", "--count", "HEAD..origin/main"): (0, "0"),
            ("cat-file", "-e", "origin/main:configs/ai26.sources.toml"): (0, ""),
        }
    )
    result = baseline_provenance(tracked, run=run)
    assert result["status"] == "current"
    assert result["behind_origin_main"] == 0
    assert result["tracked_on_origin_main"] is True


def test_a_checkout_behind_origin_main_is_named_stale(tmp_path: Path) -> None:
    tracked = tmp_path / "configs" / "ai26.sources.toml"
    tracked.parent.mkdir(parents=True)
    tracked.write_text("[feed]\n", encoding="utf-8")
    run = fake_git(
        {
            ("rev-parse", "--show-toplevel"): (0, str(tmp_path)),
            ("rev-parse", "--short", "HEAD"): (0, "0aaf8f7"),
            ("rev-list", "--count", "HEAD..origin/main"): (0, "196"),
            ("cat-file", "-e", "origin/main:configs/ai26.sources.toml"): (0, ""),
        }
    )
    result = baseline_provenance(tracked, run=run)
    assert result["status"] == "stale_checkout"
    assert result["behind_origin_main"] == 196


def test_a_file_origin_main_does_not_track_is_not_called_current(tmp_path: Path) -> None:
    tracked = tmp_path / "data" / "config" / "ai26.sources.toml"
    tracked.parent.mkdir(parents=True)
    tracked.write_text("[feed]\n", encoding="utf-8")
    run = fake_git(
        {
            ("rev-parse", "--show-toplevel"): (0, str(tmp_path)),
            ("rev-parse", "--short", "HEAD"): (0, "abc1234"),
            ("rev-list", "--count", "HEAD..origin/main"): (0, "0"),
            ("cat-file", "-e", "origin/main:data/config/ai26.sources.toml"): (1, ""),
        }
    )
    result = baseline_provenance(tracked, run=run)
    assert result["status"] == "untracked_on_origin_main"
    assert result["tracked_on_origin_main"] is False


def test_a_path_outside_git_is_reported_rather_than_guessed(tmp_path: Path) -> None:
    tracked = tmp_path / "manifest.toml"
    tracked.write_text("[feed]\n", encoding="utf-8")
    run = fake_git({("rev-parse", "--show-toplevel"): (128, "")})
    result = baseline_provenance(tracked, run=run)
    assert result["status"] == "outside_git"
    assert result["repository"] is None


def test_an_unavailable_origin_main_does_not_become_a_false_current(tmp_path: Path) -> None:
    tracked = tmp_path / "m.toml"
    tracked.write_text("[feed]\n", encoding="utf-8")
    run = fake_git(
        {
            ("rev-parse", "--show-toplevel"): (0, str(tmp_path)),
            ("rev-parse", "--short", "HEAD"): (0, "abc1234"),
            ("rev-list", "--count", "HEAD..origin/main"): (128, ""),
            ("cat-file", "-e", "origin/main:m.toml"): (0, ""),
        }
    )
    result = baseline_provenance(tracked, run=run)
    assert result["status"] == "origin_main_unavailable"
    assert result["behind_origin_main"] is None


def test_the_runner_records_the_baseline_alongside_the_drift() -> None:
    """The cycle JSON must carry the provenance, or the drift cannot be judged later."""
    source = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "laclaugpt_data_collection"
        / "ai26_laskin_runner.py"
    )
    text = source.read_text(encoding="utf-8")
    assert '"baseline": baseline' in text
    assert "baseline_provenance(tracked_plan)" in text
