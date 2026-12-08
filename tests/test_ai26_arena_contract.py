"""Offline checks for the shared AI26 arena sampling contract.

Fixture relevance and disclosure expectations belong to the downstream modules;
Collection tests only provenance, configuration and source identity.
"""
from __future__ import annotations

import json
from pathlib import Path

import yaml

from laclaugpt_data_collection.handoff import routing_metadata
from laclaugpt_data_collection.study import load_config

ROOT = Path(__file__).resolve().parents[1]
STUDIES = ROOT / "configs" / "studies"


def _yaml(name: str) -> dict:
    return yaml.safe_load((STUDIES / name).read_text(encoding="utf-8"))


def test_arena_contract_matches_across_collection_configs() -> None:
    example = _yaml("ai26.example.yaml")
    codebook = _yaml("ai26.collection-codebook.yaml")
    policy = example["arena_contract"]
    assert policy == codebook["arena_contract"]
    assert policy["version"] == "ai26-arenas-v1"
    # The topic is the codebook's, not a literal: after the FI27 merge (#666) the Finnish arena is
    # all politics, so a hard-coded "AI" made this test assert the pre-merge scope and fail against
    # the canonical codebook it is supposed to check.
    assert policy["topic"] == codebook["arena_contract"]["topic"]
    assert "Finland: all politics" in policy["topic"]
    assert policy["discovery_implies_relevance"] is False
    assert policy["discovery_implies_ideology"] is False
    assert policy["unknown"] == "retain_unattributed"
    assert policy["overlap"] == "permitted_with_evidence"
    assert policy["role_evidence"] == "required_for_public_identity"
    assert policy["operational_watchlists"] == "private"
    assert policy["grassroots_privacy"] == "restricted_pending_relevance_and_privacy_review"
    assert policy["unknown_role_privacy"] == "restricted_pending_role_review"
    assert "official_group_feeds" in policy["discovery"]
    assert "public_hashtags" in policy["discovery"]
    assert set(example["arenas"]) == set(codebook["arenas"]) == {
        "elites", "grassroots", "parliamentary",
    }
    for arena, definition in codebook["arenas"].items():
        assert example["arenas"][arena]["definition"] == definition["definition"]
        assert definition["geography"] == "global"
        assert "GLOBAL" in example["arenas"][arena]["regions"]
    assert codebook["media_policy"] == "text_only"
    assert load_config(STUDIES / "ai26.example.yaml").study == "ai26"


def test_synthetic_cases_keep_scalar_routing_and_restricted_identity() -> None:
    fixture = json.loads(
        (ROOT / "tests" / "fixtures" / "ai26_arena_cases_v1.json").read_text(
            encoding="utf-8"
        )
    )
    assert fixture["version"] == "ai26-arenas-v1"
    assert fixture["synthetic"] is True
    policy = _yaml("ai26.collection-codebook.yaml")["arena_contract"]
    for case in fixture["cases"]:
        # A scalar is a sampling route, never proof of role or relevance.
        # Overlap remains in existing private evidence metadata.
        arenas = case["arenas"]
        for arena in arenas or [""]:
            url = f"https://example.invalid/{case['id']}"
            record = {
                "source_url": url,
                "source": {"raw_metadata": {"collection_id": "ai26", "arena": arena}},
                "provenance": [{"metadata": {"arena_evidence": arenas}}],
            }
            assert routing_metadata(record) == ("ai26", arena)
            assert record["source_url"] == url
            assert record["provenance"][0]["metadata"]["arena_evidence"] == arenas
            if case["role"] != "public":
                assert case["public_identity"] == "suppress_identifiers_and_identifying_quotes"
                assert policy["role_evidence"] == "required_for_public_identity"
            if arena == "grassroots" or not arena:
                assert policy["discovery_implies_relevance"] is False
                assert policy["source_identity"] == "preserve_in_restricted_records"
