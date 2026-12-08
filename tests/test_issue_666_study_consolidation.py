"""Contract tests for the AI26/FI27 study consolidation (issue #666).

Offline and synthetic: the two codebooks are read from disk and their invariants asserted.
Nothing here contacts MongoDB, Redis, Allas, a browser or any source.

The point of these tests is to stop the decision drifting back: FI27 must not quietly become an
"active study" again, the arenas must stay global with a Finnish priority rather than a Finnish
arena, and geography/language must not collapse into arena.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

CONFIGS = Path(__file__).resolve().parents[1] / "configs" / "studies"
AI26 = CONFIGS / "ai26.collection-codebook.yaml"
FI27 = CONFIGS / "fi27.collection-codebook.yaml"


def _load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def ai26() -> dict:
    return _load(AI26)


@pytest.fixture(scope="module")
def fi27() -> dict:
    return _load(FI27)


def test_ai26_is_the_only_active_study_in_the_study_configs() -> None:
    active = []
    for path in CONFIGS.glob("*.collection-codebook.yaml"):
        doc = _load(path)
        if doc.get("status") == "active":
            active.append(doc.get("study"))
    assert active == ["ai26"], f"exactly one active study expected, got {active}"


def test_fi27_is_a_legacy_stream_not_a_study(fi27: dict) -> None:
    assert fi27["status"] == "legacy_sampling_stream"
    assert fi27["superseded_by"] == "ai26"
    # The terms stay usable and the history stays readable.
    assert fi27["discovery_terms"]["fi"]
    assert fi27["discovery_terms"]["sv"]
    assert fi27["languages"] == ["fi", "sv", "en"]


def test_ai26_declares_fi27_as_its_finnish_stream(ai26: dict) -> None:
    streams = {s["id"]: s for s in ai26["sampling_streams"]}
    assert "fi27" in streams
    stream = streams["fi27"]
    assert stream["status"] == "legacy_sampling_stream"
    assert (CONFIGS.parents[1] / stream["codebook"]).is_file(), "stream codebook path must resolve"
    assert ai26["legacy_project_aliases"] == ["fi27"]


def test_arenas_are_global_with_a_finnish_priority(ai26: dict) -> None:
    arenas = ai26["arenas"]
    assert set(arenas) == {"elites", "grassroots", "parliamentary"}
    for name, arena in arenas.items():
        assert arena["geography"] == "global", f"{name} must be global, not a Finnish arena"
        assert arena["finnish_priority"] in {"high", "primary"}, name
    # Parliament is the Finnish priority; the other two are high, not primary.
    assert arenas["parliamentary"]["finnish_priority"] == "primary"


def test_geography_and_language_are_not_inferred_from_arena(ai26: dict) -> None:
    assert ai26["geography"] == "global"
    assert set(ai26["language_priority"]) >= {"fi", "sv", "en"}
    assert ai26["language_priority"]["fi"] == "primary"
    # An arena may *declare* a language scope (the merged parliamentary arena does, from
    # FI27), but it may not introduce a language the study has not declared — language is
    # recorded per record and never inferred from the arena or the platform.
    declared = set(ai26["language_priority"])
    for name, arena in ai26["arenas"].items():
        for language in arena.get("languages", []):
            assert language in declared, f"{name} declares undeclared language {language}"


def test_collection_stays_text_only(ai26: dict) -> None:
    assert ai26["media_policy"] == "text_only"


def test_no_actor_ideology_assignment_is_introduced(ai26: dict) -> None:
    """Sampling taxonomy must not grow an actor→ideology map (paper §4.1; codebook boundary)."""
    forbidden = {"actor_ideologies", "actor_to_formation", "ideology_labels"}
    assert not (forbidden & set(ai26)), f"codebook must not assign ideology to actors: {forbidden}"
    boundary = ai26["collection_boundary"]["forbidden"]
    assert any("assigning a formation from actor identity" in item for item in boundary)
