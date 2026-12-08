"""Contracts for issue #651: the former FI27 scope lives inside AI26.

Two PRs merged the same night — #662 (this file's first version) and the owner's
#666/#668 — so the shape moved: FI27 is now a *legacy sampling stream* of AI26
(`status: legacy_sampling_stream`, `superseded_by: ai26`) rather than an arena
block inside the AI26 codebook. These tests follow that decision instead of
fighting it. What they defend is the part no merge should silently drop:

* the FI/SV discovery vocabulary and the stream's actor categories still exist
  and still agree with the AI26 study example that actually drives collection,
* every feed FI27 declared is declared once, by canonical URL, in the AI26
  manifest — a merge that leaves seven feeds declared twice is not a merge,
* nothing historical was deleted, and the merge did not widen AI26's window.

What these tests cannot check is the part that matters most in production: that
no stored record was moved, relabelled or duplicated. That is a private-store
operation, verified against the store itself, not against a public fixture.
"""
from __future__ import annotations

import re
import tomllib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
STUDIES = ROOT / "configs" / "studies"
AI26_CODEBOOK = STUDIES / "ai26.collection-codebook.yaml"
FI27_CODEBOOK = STUDIES / "fi27.collection-codebook.yaml"
AI26_STUDY = STUDIES / "ai26.example.yaml"
AI26_MANIFEST = STUDIES / "ai26.sources.example.toml"
FI27_MANIFEST = STUDIES / "fi27.sources.example.toml"


def _load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _fi27() -> dict:
    return _load(FI27_CODEBOOK)


def test_the_codebook_still_versions_the_merged_taxonomy() -> None:
    """#662 pinned v4; #667/#668 moved the file again. Pin the floor, not the number."""
    version = str(_load(AI26_CODEBOOK)["version"])

    assert version.startswith("ai26-collection-v"), version
    assert int(version.rsplit("v", 1)[1]) >= 4, (
        "absorbing FI27 changes the sampling taxonomy, so the codebook must not "
        f"still sit at v3 (got {version})"
    )


def test_fi27_is_kept_as_a_superseded_sampling_stream() -> None:
    """The merge must not be achieved by deleting what FI27 sampled."""
    data = _fi27()

    assert data["study"] == "fi27"
    assert data["version"] == "fi27-collection-v1"
    assert data["status"] == "legacy_sampling_stream"
    assert data["superseded_by"] == "ai26"


def test_the_fi_sv_vocabulary_survives_and_does_not_drift() -> None:
    """No-loss half of the merge: the stream's terms are still the ones in use."""
    stream_terms = _fi27()["discovery_terms"]
    hints = _load(AI26_STUDY)["discovery_hints"]["parliamentary_signifiers"]

    for language in ("fi", "sv"):
        assert stream_terms[language], f"FI27 {language} vocabulary disappeared"
        assert hints[language] == stream_terms[language], (
            f"the AI26 study example and the FI27 stream disagree on the {language} "
            "discovery vocabulary, so one of them is stale"
        )


def test_the_stream_keeps_its_actor_categories_and_platforms() -> None:
    data = _fi27()

    assert len(data["actor_categories"]) == 6
    assert "parliamentary groups" in " ".join(data["actor_categories"])
    for platform in ("eduskunta", "rss", "web", "x", "tiktok", "instagram"):
        assert platform in data["platforms"], f"the FI27 stream lost {platform}"


def test_the_ai26_example_records_the_merged_scope_without_widening_the_window() -> None:
    data = _load(AI26_STUDY)
    merged = data["merged_study_scope"][0]

    assert merged["study"] == "fi27"
    assert merged["arena"] == "parliamentary"
    assert str(merged["sampling_start"]) == "2026-12-06"
    assert merged["pilot_party"] == "vasemmistoliitto"
    assert merged["pilot_basis"] == "technical_validation_not_ideological_preference"

    # The merged sampling start is recorded, never applied over the study window.
    assert str(data["window"]["start"]) == "2026-09-01"
    assert str(data["window"]["end"]) == "2026-12-31"


def test_the_public_example_still_enables_no_browser_platform_it_cannot_feed() -> None:
    """Design intent is not reachability (the #249 rule the arena lists follow)."""
    platforms = _load(AI26_STUDY)["platforms"]

    assert platforms["tiktok"]["enabled"] is False
    assert platforms["instagram"]["enabled"] is False


# --- source-manifest parity -------------------------------------------------
# A merge that leaves the same feed declared twice is not a merge: the study
# then describes a coverage it does not have, and the collector spends budget
# re-polling one URL under two source names.


def _canonical_feed(url: str) -> str:
    """Scheme, `www.` and a trailing slash are spelling, not a different feed."""
    canonical = url.strip().lower()
    canonical = re.sub(r"^https?://", "", canonical)
    canonical = re.sub(r"^www\.", "", canonical)
    return canonical.rstrip("/")


def _feeds(path: Path) -> list[dict]:
    return tomllib.loads(path.read_text(encoding="utf-8")).get("feed", [])


def test_no_feed_is_declared_twice_in_the_ai26_manifest() -> None:
    seen: dict[str, list[str]] = {}
    for row in _feeds(AI26_MANIFEST):
        seen.setdefault(_canonical_feed(row["feed_url"]), []).append(row["name"])

    duplicated = {url: names for url, names in seen.items() if len(names) > 1}
    assert not duplicated, (
        "the same feed is declared under several names, so it is polled several "
        f"times per cycle: {duplicated}"
    )


def test_every_fi27_feed_is_declared_in_the_ai26_manifest() -> None:
    """No-loss half of the merge: FI27's source families all survive the move."""
    declared = {_canonical_feed(row["feed_url"]) for row in _feeds(AI26_MANIFEST)}
    missing = [
        row["feed_url"]
        for row in _feeds(FI27_MANIFEST)
        if _canonical_feed(row["feed_url"]) not in declared
    ]
    assert not missing, f"FI27 feeds that the AI26 manifest does not declare: {missing}"


def test_the_retired_duplicate_declarations_are_recorded_in_the_manifest() -> None:
    """Retiring a row must not delete its provenance.

    The FI27 merge first appended `finnish_politics_party_*` (and an earlier
    `sdp_fi`) next to rows that already declared the same URLs. They are gone as
    rows; the manifest still says which names they were and which row absorbed
    them, and that note is what this test guards.
    """
    text = AI26_MANIFEST.read_text(encoding="utf-8")

    for retired in (
        "finnish_politics_party_kokoomus",
        "finnish_politics_party_sdp",
        "finnish_politics_party_vihreat",
        "finnish_politics_party_vasemmisto",
        "finnish_politics_party_perussuomalaiset",
        "finnish_politics_party_keskusta",
        "finnish_politics_party_kd",
        "sdp_fi",
    ):
        assert retired in text, f"the retired declaration {retired} left no provenance behind"

    declared_names = {row["name"] for row in _feeds(AI26_MANIFEST)}
    assert not declared_names & {
        "finnish_politics_party_kokoomus",
        "sdp_fi",
    }, "a retired duplicate is declared again"


def test_fi27_manifest_is_preserved_as_the_historical_record() -> None:
    rows = _feeds(FI27_MANIFEST)

    assert len(rows) == 12, "the FI27 manifest documents what FI27 sampled; keep all rows"
    assert all(row["feed_url"] for row in rows)
