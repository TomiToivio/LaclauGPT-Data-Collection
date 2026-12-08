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
    assert data["version"] == "ai26-collection-v4", (
        "absorbing FI27 changes the sampling taxonomy, so the codebook needs a "
        "new version rather than an in-place edit of v3"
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
