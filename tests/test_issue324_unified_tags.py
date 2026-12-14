"""Unified topical tags (#324): the rule matrix from the owner directive, on synthetic inputs.

No corpus content, no private settings file: the taxonomy used here is built inline, which is also the
proof that the public mechanism does not depend on the private list being present.
"""

from __future__ import annotations

import pytest

from laclaugpt_data_collection.unified_tags import (
    TAGS,
    TIER_NORMAL,
    TIER_SENSITIVE,
    Taxonomy,
    TaxonomyError,
    derive_tags,
    sensitivity_tier,
)

TAXONOMY = Taxonomy.from_mapping(
    {
        "tags": {name: {} for name in TAGS},
        "legacy_names": {
            "AI26": "AI",
            "HU26": "HU",
            "BR26": "BR",
            "KE24": "KE",
            "VE24": "VE",
            "FI24": "FI",
            "EP24": "EU",
        },
    }
)


def tags(**kwargs) -> list[str]:
    return derive_tags(taxonomy=TAXONOMY, **kwargs)[0]


def test_li_andersson_on_ai_in_finland_gets_all_three_tags():
    """The owner's worked example: FI + AI + EU, not EU alone and not FI alone."""
    assert tags(language="fi", countries=["FI"], ai_relevant=True, legacy_collection="AI26") == [
        "AI",
        "FI",
        "EU",
    ]


def test_hungarian_politics_gets_hu_and_eu():
    assert tags(language="hu", countries=["HU"], legacy_collection="HU26") == ["HU", "EU"]


def test_finnish_language_ai_tutorial_gets_fi_eu_ai_even_without_finnish_country():
    """Language always adds its tag; EU comes from the language's member state, not from the topic."""
    assert tags(language="fi", countries=[], ai_relevant=True) == ["AI", "FI", "EU"]


def test_brazilian_reporting_about_venezuela_carries_both_countries():
    assert tags(language="pt", countries=["BR", "VE"], legacy_collection="BR26") == ["BR", "VE"]


def test_kenyan_gen_z_coverage_is_tagged_by_collection_even_if_relevance_misses():
    assert tags(language="en", countries=["KE"], legacy_collection="KE24") == ["KE"]


def test_shared_language_alone_does_not_create_a_country():
    """Portuguese is spoken in Brazil and Portugal: a language is not a place."""
    assert tags(language="pt", countries=[]) == []


def test_shared_language_confirms_a_country_that_evidence_established():
    assert tags(language="pt", countries=["BR"]) == ["BR"]


def test_european_but_not_eu_gets_no_eu_tag():
    """Switzerland is European and not a member state; geography is not membership."""
    assert tags(language="de", countries=["CH"]) == []


def test_eu_membership_alone_adds_eu_alongside_the_country_tag():
    assert tags(language="pl", countries=["PL"]) == ["EU"]


def test_tags_are_sorted_in_canonical_order_regardless_of_input_order():
    assert tags(language="fi", countries=["KE", "FI"], ai_relevant=True) == ["AI", "KE", "FI", "EU"]


def test_evidence_names_the_rule_for_every_tag():
    _, evidence = derive_tags(
        taxonomy=TAXONOMY,
        language="fi",
        countries=["FI"],
        ai_relevant=True,
        legacy_collection="AI26",
    )
    rules = {row["tag"]: row["rule"] for row in evidence}
    assert rules["AI"] == "ai_relevance"
    assert rules["FI"] == "language"
    # EU is added by the first rule that establishes it: here the language, since fi implies an EU member
    # state. A country-only record uses `eu_membership` instead (asserted separately below).
    assert rules["EU"] == "language_member_state"


def test_eu_from_country_evidence_is_recorded_as_membership():
    _, evidence = derive_tags(taxonomy=TAXONOMY, countries=["PL"])
    assert {row["tag"]: row["rule"] for row in evidence}["EU"] == "eu_membership"


def test_legacy_collection_tag_is_recorded_as_provenance_not_relevance():
    _, evidence = derive_tags(taxonomy=TAXONOMY, legacy_collection="EP24")
    assert evidence == [{"tag": "EU", "rule": "legacy_collection", "value": "EP24"}]


def test_unknown_tag_in_taxonomy_is_refused():
    with pytest.raises(TaxonomyError, match="unknown tag"):
        Taxonomy.from_mapping({"tags": {"AI": {}, "XX": {}}})


def test_legacy_name_mapping_to_undeclared_tag_is_refused():
    with pytest.raises(TaxonomyError, match="undeclared tags"):
        Taxonomy.from_mapping({"tags": {"AI": {}}, "legacy_names": {"AI26": "XX"}})


def test_mobile_ethnography_is_sensitive_and_scrapers_are_normal():
    assert sensitivity_tier("HU26Mobile") == TIER_SENSITIVE
    assert sensitivity_tier("EP24_Mobile") == TIER_SENSITIVE
    assert sensitivity_tier("EP2024V3") == TIER_NORMAL


def test_an_unknown_acquisition_method_defaults_to_sensitive():
    """The unrecoverable error is treating restricted material as normal, so unknown means sensitive."""
    assert sensitivity_tier("something-new") == TIER_SENSITIVE
    assert sensitivity_tier(None) == TIER_SENSITIVE


def test_record_carries_tags_and_the_sensitivity_tier():
    from laclaugpt_data_collection.models import CanonicalRecord
    from laclaugpt_data_collection.unified_tags import apply_tags

    record = CanonicalRecord(source_url="https://example.invalid/p/1")
    record.content.language = "fi"
    record.legacy = {"collection": "AI26"}
    result = apply_tags(record, countries=["FI"], ai_relevant=True, taxonomy=TAXONOMY)
    assert result == ["AI", "FI", "EU"]
    assert record.tags == ["AI", "FI", "EU"]
    assert record.legacy["sensitivity_tier"] == TIER_SENSITIVE  # AI26 has no declared tier
    assert record.tag_evidence[0]["rule"] == "ai_relevance"
