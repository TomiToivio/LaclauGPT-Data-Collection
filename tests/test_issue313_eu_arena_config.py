"""Issue #313 — the EU parliamentary arena in the AI26 study configuration.

The collection codebook and the reference study config must agree about the arena: a vocabulary
that differs between the two is how a sampling decision becomes an analytical claim by accident.
These tests pin the block and its limits.

Synthetic configuration only; nothing here contacts a source or reads a corpus.
"""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
STUDIES = ROOT / "configs" / "studies"

EP24_LANGUAGES = {"en", "fi", "sv", "fr", "de", "es", "pl", "pt", "hu", "bg", "hr"}
EP24_COUNTRIES = {"FI", "SE", "FR", "DE", "ES", "PL", "PT", "HU", "BG", "HR"}
THEME_SET = {
    "campaign and campaigning",
    "economy and finance",
    "far-right parties",
    "voters and voting",
    "politicians",
    "climate, sustainability and environmentalism",
    "grievance politics",
    "migration",
    "security",
    "democracy",
    "EU institutions",
    "European Parliament",
    "euroscepticism",
    "EU integration",
    "elections",
}


def _yaml(name: str) -> dict:
    return yaml.safe_load((STUDIES / name).read_text(encoding="utf-8"))


def test_both_configs_declare_the_same_eu_arena_block() -> None:
    example = _yaml("ai26.example.yaml")["arenas"]["parliamentary"]["eu_parliamentary_arena"]
    codebook = _yaml("ai26.collection-codebook.yaml")["arenas"]["parliamentary"][
        "eu_parliamentary_arena"
    ]
    for key in ("basis", "wider_focus_than_ai26", "permanence", "countries", "languages"):
        assert example[key] == codebook[key], key
    assert example["theme_set"] == codebook["theme_set"]


def test_arena_carries_every_ep24_country_and_language() -> None:
    block = _yaml("ai26.collection-codebook.yaml")["arenas"]["parliamentary"][
        "eu_parliamentary_arena"
    ]
    assert set(block["countries"]) == EP24_COUNTRIES
    assert set(block["languages"]) == EP24_LANGUAGES
    # The arena's own declared language list must carry them, or the block is decoration.
    arena = _yaml("ai26.collection-codebook.yaml")["arenas"]["parliamentary"]
    assert EP24_LANGUAGES <= set(arena["languages"])


def test_theme_set_is_the_permanent_ep24_set() -> None:
    block = _yaml("ai26.collection-codebook.yaml")["arenas"]["parliamentary"][
        "eu_parliamentary_arena"
    ]
    assert set(block["theme_set"]) == THEME_SET
    assert block["permanence"] == "followed_permanently_not_per_cycle"
    assert block["wider_focus_than_ai26"] is True


def test_every_declared_arena_language_is_declared_by_the_study() -> None:
    codebook = _yaml("ai26.collection-codebook.yaml")
    declared = set(codebook["language_priority"])
    for arena in codebook["arenas"].values():
        for language in arena.get("languages", []):
            assert language in declared, language


def test_elite_and_grassroots_arenas_are_not_widened() -> None:
    """The wider focus is the EU parliamentary arena's; the other arenas keep AI26's limits."""
    arenas = _yaml("ai26.collection-codebook.yaml")["arenas"]
    for name in ("elites", "grassroots"):
        assert "eu_parliamentary_arena" not in arenas[name], name
        assert set(arenas[name].get("languages", [])) <= {"en", "fi", "sv"}, name


def test_block_declares_scope_not_coverage() -> None:
    note = _yaml("ai26.collection-codebook.yaml")["arenas"]["parliamentary"][
        "eu_parliamentary_arena"
    ]["note"].casefold()
    assert "not evidence" in note or "not coverage" in note or "declares" in note


def test_brazil26_declares_its_own_frame_without_relabelling() -> None:
    """#313: the mechanism travels, the vocabulary does not. Brazil26 keeps its own arenas."""
    codebook = _yaml("brazil26.collection-codebook.yaml")
    frame = codebook["reprocessing_frame"]
    assert frame["languages"] == ["pt", "en"]
    assert set(codebook["language_priority"]) >= {"pt", "en"}
    # Its arenas are its own; the AI26 three-arena set must not be imported.
    assert set(codebook["arenas"]) == {"candidate", "party", "institutional", "media"}
    assert "eu_parliamentary_arena" not in codebook["arenas"].get("candidate", {})
    # The theme set is a research decision, not copied from EP24.
    assert frame["theme_set_status"] == "pending_research_decision"
    assert frame["translation"] == "stage0_decision_per_case"


def test_fi27_stream_keeps_its_language_frame() -> None:
    """FI27 is a sampling stream inside AI26; its declared languages are fi/sv/en, not EP24's."""
    fi27 = _yaml("fi27.collection-codebook.yaml")
    assert set(fi27["languages"]) == {"fi", "sv", "en"}
    assert "eu_parliamentary_arena" not in str(fi27)
