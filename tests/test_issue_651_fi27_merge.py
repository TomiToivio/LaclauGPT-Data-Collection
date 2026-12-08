"""Contracts for issue #651: AI26 absorbs the former FI27 sampling scope.

The merge is a *sampling* merge, and that is exactly what can be checked
mechanically: every actor category, discovery term and platform that FI27
sampled must still be findable in AI26's codebook, the FI27 codebook must stay
on disk unrewritten as the historical record, and the merge must not quietly
widen AI26's collection window or enable a platform no stage can feed.

What these tests cannot check is the part that matters most in production: that
no stored record was moved, relabelled or duplicated. That is a private-store
operation, verified against the store itself, not against a public fixture.
"""
from __future__ import annotations

from pathlib import Path

import yaml

from laclaugpt_data_collection.study import StudyConfig

ROOT = Path(__file__).resolve().parents[1]
STUDIES = ROOT / "configs" / "studies"
AI26_CODEBOOK = STUDIES / "ai26.collection-codebook.yaml"
FI27_CODEBOOK = STUDIES / "fi27.collection-codebook.yaml"
AI26_STUDY = STUDIES / "ai26.example.yaml"


def _load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _fi27() -> dict:
    return _load(FI27_CODEBOOK)


def _ai26_parliamentary() -> dict:
    return _load(AI26_CODEBOOK)["arenas"]["parliamentary"]


def test_ai26_codebook_declares_the_fi27_lineage() -> None:
    data = _load(AI26_CODEBOOK)

    assert data["study"] == "ai26"
    # The merge must move the taxonomy version past v3, but later merges keep
    # bumping it (#666 went to v5 the same night), so pin the floor, not the
    # number: a hard pin turned every subsequent bump into a red main.
    version = data["version"]
    assert version.startswith("ai26-collection-v"), version
    assert int(version.rsplit("v", 1)[1]) >= 4, (
        "absorbing FI27 changes the sampling taxonomy, so the codebook needs a "
        f"new version rather than an in-place edit of v3 (got {version})"
    )

    lineage = [row for row in data["study_lineage"] if row["study"] == "fi27"]
    assert len(lineage) == 1, "exactly one FI27 lineage row"
    row = lineage[0]
    assert row["issue"] == 651
    assert row["merged"] == "2026-12-08"
    assert row["arenas_absorbed"] == ["parliamentary"]
    assert row["codebook"] == _fi27()["version"]


def test_every_fi27_discovery_term_survives_the_merge() -> None:
    """No-loss check: FI27's FI/SV vocabulary must be a subset of AI26's."""
    merged = _ai26_parliamentary()["discovery_terms"]
    for language, terms in _fi27()["discovery_terms"].items():
        assert language in merged, f"AI26 parliamentary arena lost the {language} terms"
        missing = [term for term in terms if term not in merged[language]]
        assert not missing, f"FI27 {language} discovery terms dropped by the merge: {missing}"


def test_every_fi27_actor_category_survives_the_merge() -> None:
    merged = _ai26_parliamentary()["actor_categories"]
    missing = [row for row in _fi27()["actor_categories"] if row not in merged]
    assert not missing, f"FI27 actor categories dropped by the merge: {missing}"


def test_every_fi27_platform_survives_the_merge() -> None:
    merged = _ai26_parliamentary()["platforms"]
    missing = [row for row in _fi27()["platforms"] if row not in merged]
    assert not missing, f"FI27 platforms dropped by the merge: {missing}"


def test_the_merged_arena_keeps_the_fi27_scope_and_languages() -> None:
    fi27 = _fi27()
    parliamentary = _ai26_parliamentary()

    assert parliamentary["merged_from"] == "fi27"
    assert sorted(parliamentary["languages"]) == sorted(fi27["languages"])
    assert "not a collection" in " ".join(parliamentary["scope"].split()).lower(), (
        "the election date must stay a context, not a stop date"
    )


def test_fi27_codebook_is_preserved_as_the_historical_record() -> None:
    """The merge must not be achieved by editing FI27 out of existence."""
    data = _fi27()

    assert data["study"] == "fi27"
    assert data["version"] == "fi27-collection-v1", (
        "the FI27 codebook documents what FI27 sampled; rewriting it would "
        "destroy the provenance the merge is supposed to preserve"
    )
    assert data["discovery_terms"]["fi"], "FI27 vocabulary must stay on disk"
    assert data["actor_categories"]


def test_ai26_study_config_still_loads_and_records_the_merge() -> None:
    data = _load(AI26_STUDY)
    config = StudyConfig(data, source=str(AI26_STUDY))

    assert config.study == "ai26"
    merged = data["merged_study_scope"][0]
    assert merged["study"] == "fi27"
    assert merged["issue"] == 651
    assert merged["arena"] == "parliamentary"
    assert merged["pilot_party"] == "vasemmistoliitto"
    assert merged["pilot_basis"] == "technical_validation_not_ideological_preference"


def test_the_public_example_still_enables_no_browser_platform_it_cannot_feed() -> None:
    """Design intent is not reachability (the #249 rule the arena lists follow)."""
    platforms = _load(AI26_STUDY)["platforms"]

    assert platforms["tiktok"]["enabled"] is False
    assert platforms["instagram"]["enabled"] is False


def test_the_merge_does_not_widen_the_ai26_collection_window() -> None:
    data = _load(AI26_STUDY)
    window = data["window"]
    merged = data["merged_study_scope"][0]

    assert str(window["start"]) == "2026-09-01"
    assert str(window["end"]) == "2026-12-31"
    assert str(merged["sampling_start"]) == "2026-12-06", (
        "the merged arena's sampling start is recorded, not applied to the study window"
    )


def test_the_example_carries_the_same_fi_sv_vocabulary() -> None:
    """The study config and the codebook must not drift apart on discovery terms."""
    hints = _load(AI26_STUDY)["discovery_hints"]["parliamentary_signifiers"]
    merged = _ai26_parliamentary()["discovery_terms"]

    for language in ("fi", "sv"):
        assert hints[language] == merged[language]


# --- source-manifest parity -------------------------------------------------
# A merge that leaves the same feed declared twice is not a merge: the study
# then describes a coverage it does not have, and the collector spends budget
# re-polling one URL under two source names.

AI26_MANIFEST = STUDIES / "ai26.sources.example.toml"
FI27_MANIFEST = STUDIES / "fi27.sources.example.toml"


def _canonical_feed(url: str) -> str:
    """Scheme, `www.` and a trailing slash are spelling, not a different feed."""
    import re

    canonical = url.strip().lower()
    canonical = re.sub(r"^https?://", "", canonical)
    canonical = re.sub(r"^www\.", "", canonical)
    return canonical.rstrip("/")


def _feeds(path: Path) -> list[dict]:
    import tomllib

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

    # The retirement note must not re-introduce a row for them.
    declared_names = {row["name"] for row in _feeds(AI26_MANIFEST)}
    assert not declared_names & {
        "finnish_politics_party_kokoomus",
        "sdp_fi",
    }, "a retired duplicate is declared again"


def test_fi27_manifest_is_preserved_as_the_historical_record() -> None:
    rows = _feeds(FI27_MANIFEST)

    assert len(rows) == 12, "the FI27 manifest documents what FI27 sampled; keep all rows"
    assert all(row["feed_url"] for row in rows)

