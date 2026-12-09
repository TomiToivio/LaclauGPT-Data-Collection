# -*- coding: utf-8 -*-
"""Issue #666: the coverage matrix is measured from the frame, and it cannot drift.

The defect this pins is a documentation one with a data consequence. #666's acceptance criterion asks
for "a coverage matrix ... [that demonstrates] Finnish prioritization within all three global
arenas". The matrix was a hand-written table: it was correct when written and unverifiable
afterwards, and the manifest changed under it twice in the same week (12 party feeds on 2026-12-06,
Instagram/TikTok parliamentary rows on 2026-12-08).

The contract, therefore:

* the matrix is **generated** from the manifest and the codebook; the committed document must equal a
  fresh render, so a manifest edit that is not re-rendered fails here rather than misleading a reader;
* the arena vocabulary comes from one place. The codebook's `arenas:` block and the audit's
  ``KNOWN_ARENAS`` must agree -- two vocabularies is how a row lands in an arena nothing else knows;
* **fi-host** is a property of the URL and **declared language** is a property of the row. They are
  counted separately and never summed into a single "Finnish" figure, because one is a domain and the
  other is a claim the collector records with ``language_method = source_metadata``;
* hygiene faults are findings, and the hard ones fail ``--check-strict``: a row polled twice
  overstates distinct sources, and an arena the codebook does not define cannot be interpreted
  downstream.

Offline only: the tests build synthetic manifests in ``tmp_path`` and never read the corpus.
"""
from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from laclaugpt_data_collection.ai26_arena_coverage import (
    BLOCK_BEGIN,
    BLOCK_END,
    DEFAULT_CODEBOOK,
    DEFAULT_DOC,
    DEFAULT_MANIFEST,
    build,
    findings,
    load_arenas,
    load_frame,
    main,
    render_markdown,
    replace_block,
)
from laclaugpt_data_collection.corpus_audit import KNOWN_ARENAS

REPO = Path(__file__).resolve().parents[1]

CODEBOOK = """
version: ai26-collection-v5
arenas:
  elites: {definition: leaders and their organisations}
  grassroots: {definition: people without a public role}
  parliamentary: {definition: public roles of parliamentary democracy}
"""


def write_manifest(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "sources.toml"
    path.write_text(body, encoding="utf-8")
    return path


def write_codebook(tmp_path: Path, body: str = CODEBOOK) -> Path:
    path = tmp_path / "codebook.yaml"
    path.write_text(body, encoding="utf-8")
    return path


def write_doc(tmp_path: Path, block: str = "") -> Path:
    path = tmp_path / "doc.md"
    path.write_text(f"# doc\n\n{BLOCK_BEGIN}\n{block}{BLOCK_END}\n\ntrailing prose\n", encoding="utf-8")
    return path


# --------------------------------------------------------------------------- frame reading


def test_rows_are_read_from_every_table_with_their_collection_target(tmp_path: Path) -> None:
    manifest = write_manifest(
        tmp_path,
        """
[[feed]]
name = "a"
feed_url = "https://example.fi/feed"
homepage = "https://example.fi"
arena = "elites"
source_family = "family"
priority = "P1"

[[x_account]]
name = "b"
handle = "someone"
arena = "parliamentary"
source_family = "family"
priority = "P2"
""",
    )
    rows = load_frame(manifest)
    assert [row.name for row in rows] == ["a", "b"]
    assert rows[0].target == "https://example.fi/feed"
    assert rows[0].source_class == "RSS/Atom feed"
    assert rows[1].target == "someone"
    assert rows[1].source_class == "X account"


def test_active_is_honoured_because_two_tables_disable_through_it(tmp_path: Path) -> None:
    """``youtube_source`` and ``scholarly_query`` use ``active``; feeds use ``enabled``."""
    manifest = write_manifest(
        tmp_path,
        """
[[youtube_source]]
name = "yt"
active = false
arena = "elites"
source_family = "family"
priority = "P1"
inactive_reason = "no video urls"

[[feed]]
name = "feed"
enabled = false
feed_url = "https://example.org/feed"
arena = "elites"
source_family = "family"
priority = "P1"
inactive_reason = "stale"
""",
    )
    rows = {row.name: row for row in load_frame(manifest)}
    assert rows["yt"].enabled is False
    assert rows["feed"].enabled is False


def test_fi_host_is_a_domain_property_and_not_a_language_claim(tmp_path: Path) -> None:
    manifest = write_manifest(
        tmp_path,
        """
[[feed]]
name = "finnish_domain"
feed_url = "https://www.example.fi/feed"
arena = "elites"
source_family = "family"
priority = "P1"

[[feed]]
name = "finnish_language_on_global_domain"
feed_url = "https://example.com/feed"
language = "fi"
arena = "elites"
source_family = "family"
priority = "P1"
""",
    )
    rows = {row.name: row for row in load_frame(manifest)}
    assert rows["finnish_domain"].fi_host is True
    assert rows["finnish_domain"].language == ""
    assert rows["finnish_language_on_global_domain"].fi_host is False
    assert rows["finnish_language_on_global_domain"].language == "fi"


def test_the_codebook_vocabulary_and_the_audit_vocabulary_agree() -> None:
    """Two arena vocabularies is how a row lands in an arena nothing downstream knows."""
    version, arenas = load_arenas(DEFAULT_CODEBOOK)
    assert version.startswith("ai26-collection-v")
    assert tuple(arenas) == tuple(KNOWN_ARENAS)


# --------------------------------------------------------------------------- findings


def test_a_row_polled_twice_is_a_hard_finding(tmp_path: Path) -> None:
    manifest = write_manifest(
        tmp_path,
        """
[[web_source]]
name = "podcast"
homepage = "https://example.org/podcast"
arena = "elites"
source_family = "family"
priority = "P1"

[[web_source]]
name = "podcast"
homepage = "https://example.org/podcast"
arena = "elites"
source_family = "family"
priority = "P2"
""",
    )
    issues = findings(load_frame(manifest), KNOWN_ARENAS)
    assert [issue.code for issue in issues] == ["duplicate_row"]
    assert issues[0].hard is True


def test_an_arena_the_codebook_does_not_define_is_a_hard_finding(tmp_path: Path) -> None:
    manifest = write_manifest(
        tmp_path,
        """
[[feed]]
name = "typo"
feed_url = "https://example.org/feed"
arena = "grassroot"
source_family = "family"
priority = "P1"

[[feed]]
name = "blank"
feed_url = "https://example.org/other"
arena = ""
source_family = "family"
priority = "P1"
""",
    )
    codes = [issue.code for issue in findings(load_frame(manifest), KNOWN_ARENAS)]
    assert codes.count("arena_unknown") == 1
    assert codes.count("arena_missing") == 1


def test_an_undeclarable_language_is_a_hard_finding(tmp_path: Path) -> None:
    manifest = write_manifest(
        tmp_path,
        """
[[feed]]
name = "typo"
feed_url = "https://example.org/feed"
language = "finnish"
arena = "elites"
source_family = "family"
priority = "P1"
""",
    )
    issues = findings(load_frame(manifest), KNOWN_ARENAS)
    assert [issue.code for issue in issues] == ["language_unknown"]
    assert issues[0].hard is True


def test_a_disabled_row_without_a_reason_is_reported_but_not_gated(tmp_path: Path) -> None:
    """A retired source should say why, but a missing note is not a wrong configuration."""
    manifest = write_manifest(
        tmp_path,
        """
[[feed]]
name = "retired"
feed_url = "https://example.org/feed"
enabled = false
arena = "elites"
source_family = "family"
priority = "P1"
""",
    )
    issues = findings(load_frame(manifest), KNOWN_ARENAS)
    assert [issue.code for issue in issues] == ["disabled_without_reason"]
    assert issues[0].hard is False


def test_the_committed_frame_has_no_hard_findings() -> None:
    """The example manifest is the public reference frame; it must be hygienic."""
    hard = [issue for issue in findings(load_frame(DEFAULT_MANIFEST), KNOWN_ARENAS) if issue.hard]
    assert not hard, [f"{issue.code}: {issue.message}" for issue in hard]


# --------------------------------------------------------------------------- rendering


def test_the_matrix_counts_paths_per_arena_and_keeps_the_two_finnish_measures_apart(
    tmp_path: Path,
) -> None:
    manifest = write_manifest(
        tmp_path,
        """
[[feed]]
name = "fi_domain"
feed_url = "https://example.fi/feed"
arena = "elites"
source_family = "family"
priority = "P1"

[[feed]]
name = "declared_fi"
feed_url = "https://example.com/feed"
language = "fi"
arena = "parliamentary"
source_family = "family"
priority = "P1"

[[feed]]
name = "global"
feed_url = "https://example.org/feed"
arena = "grassroots"
source_family = "family"
priority = "P2"
""",
    )
    block = render_markdown(load_frame(manifest), ("elites", "grassroots", "parliamentary"),
                            "ai26-collection-v5", "manifest.toml")
    assert "| elites | 1 | 1 | 1 | 0 | 100 % |" in block
    assert "| parliamentary | 1 | 1 | 0 | 1 | 0 % |" in block
    assert "| grassroots | 1 | 1 | 0 | 0 | 0 % |" in block


def test_the_render_is_deterministic_and_carries_no_timestamp(tmp_path: Path) -> None:
    """A timestamp in the block would make ``--check`` fail on every run."""
    manifest = write_manifest(
        tmp_path,
        """
[[feed]]
name = "a"
feed_url = "https://example.fi/feed"
arena = "elites"
source_family = "family"
priority = "P1"
""",
    )
    rows = load_frame(manifest)
    first = render_markdown(rows, ("elites",), "ai26-collection-v5", "manifest.toml")
    second = render_markdown(rows, ("elites",), "ai26-collection-v5", "manifest.toml")
    assert first == second
    assert "20" not in first.split("codebook")[0].replace("2026", "")


def test_an_arena_with_no_paths_is_shown_as_zero_not_omitted(tmp_path: Path) -> None:
    """The empty arena is the finding; dropping the row would hide it."""
    manifest = write_manifest(
        tmp_path,
        """
[[feed]]
name = "a"
feed_url = "https://example.fi/feed"
arena = "elites"
source_family = "family"
priority = "P1"
""",
    )
    block = render_markdown(load_frame(manifest), ("elites", "grassroots"),
                            "ai26-collection-v5", "manifest.toml")
    assert "| grassroots | 0 | 0 | 0 | 0 | — | — |" in block


def test_a_row_outside_the_codebook_is_excluded_and_named(tmp_path: Path) -> None:
    manifest = write_manifest(
        tmp_path,
        """
[[feed]]
name = "stray"
feed_url = "https://example.fi/feed"
arena = "elsewhere"
source_family = "family"
priority = "P1"
""",
    )
    block = render_markdown(load_frame(manifest), ("elites",), "ai26-collection-v5",
                            "manifest.toml")
    assert "**1 path(s) fall outside the codebook's arenas**" in block


# --------------------------------------------------------------------------- block replacement


def test_replace_block_swaps_only_the_marked_region(tmp_path: Path) -> None:
    doc = write_doc(tmp_path)
    updated = replace_block(doc.read_text(encoding="utf-8"), "NEW")
    assert "NEW" in updated
    assert updated.endswith("trailing prose\n")


def test_replace_block_refuses_a_document_without_markers(tmp_path: Path) -> None:
    """Silently appending a second block is how a generated table forks into two."""
    path = tmp_path / "doc.md"
    path.write_text("# doc without markers\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no .*block to replace"):
        replace_block(path.read_text(encoding="utf-8"), "NEW")


# --------------------------------------------------------------------------- the gate


def test_the_committed_coverage_block_matches_the_committed_manifest() -> None:
    """This is the gate: edit the manifest, re-run ``--write``, or CI's pytest job fails."""
    _block, _issues, expected = build(DEFAULT_MANIFEST, DEFAULT_CODEBOOK, DEFAULT_DOC)
    committed = DEFAULT_DOC.read_text(encoding="utf-8")
    assert committed == expected, (
        "docs/AI26_STUDY_CONSOLIDATION.md has a stale coverage block; "
        "run `python tools/ai26_arena_coverage.py --write`"
    )


def test_check_strict_passes_on_the_committed_tree(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--check-strict"]) == 0
    assert capsys.readouterr().err == ""


def test_check_fails_when_the_document_is_stale(tmp_path: Path) -> None:
    manifest = write_manifest(
        tmp_path,
        """
[[feed]]
name = "a"
feed_url = "https://example.fi/feed"
arena = "elites"
source_family = "family"
priority = "P1"
""",
    )
    doc = write_doc(tmp_path, "stale text\n")
    codebook = write_codebook(tmp_path)
    assert main(["--manifest", str(manifest), "--codebook", str(codebook),
                 "--doc", str(doc), "--check"]) == 1


def test_check_strict_fails_on_a_hygiene_fault_even_when_the_block_is_current(
    tmp_path: Path,
) -> None:
    """Drift and hygiene are different failures; the strict mode covers both."""
    manifest = write_manifest(
        tmp_path,
        """
[[feed]]
name = "a"
feed_url = "https://example.fi/feed"
arena = "elites"
source_family = "family"
priority = "P1"

[[feed]]
name = "a"
feed_url = "https://example.fi/feed"
arena = "elites"
source_family = "family"
priority = "P1"
""",
    )
    codebook = write_codebook(tmp_path)
    doc = write_doc(tmp_path)
    assert main(["--manifest", str(manifest), "--codebook", str(codebook),
                 "--doc", str(doc), "--write"]) == 0
    assert main(["--manifest", str(manifest), "--codebook", str(codebook),
                 "--doc", str(doc), "--check"]) == 0
    assert main(["--manifest", str(manifest), "--codebook", str(codebook),
                 "--doc", str(doc), "--check-strict"]) == 1


def test_the_example_manifest_is_still_a_single_parsable_frame() -> None:
    """A guard against the merge itself: both duplicated rows were removed, not renamed."""
    data = tomllib.loads(DEFAULT_MANIFEST.read_text(encoding="utf-8"))
    web_sources = [row["homepage"] for row in data.get("web_source") or []]
    assert len(web_sources) == len(set(web_sources)), "duplicate web_source homepage survived"
    feed_urls = [row["feed_url"] for row in data.get("feed") or []]
    assert len(feed_urls) == len(set(feed_urls)), "duplicate feed_url survived"
