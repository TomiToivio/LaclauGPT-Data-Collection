"""Unified topical tags on collected records (#324, owner directive 2026-12-14).

One shared corpus, tagged rather than partitioned. Tags are *topical*: `AI` is AI content from anywhere,
`HU` is Hungarian politics, `EU` is European politics (renamed from EP24). Year suffixes are gone.

This module ships the **mechanism**. The taxonomy itself is configuration and lives in the private
repository (`config/shared/unified-tags.yaml`); the public repository must not carry the private source
list. Load it by path::

    taxonomy = load_taxonomy(os.environ["LACLAUGPT_UNIFIED_TAGS"])

Two rules are easy to get wrong and are therefore encoded here rather than in a prompt:

1. **A language tag is not a place tag.** Finnish-language text always adds `FI` (the owner's rule), but
   Portuguese is spoken in Brazil and Portugal, and Spanish in a dozen countries — so `pt`/`es` never add a
   country tag on their own. Country tags need country evidence.
2. **`EU` accompanies a member state, it does not replace it.** Li Andersson speaking about AI in Finland
   gets `FI + AI + EU`, not `EU` alone. European geography alone is not EU membership either: a Swiss or
   Serbian item is European but not EU.

Tags are derived from evidence that already exists on the record (detected language, country evidence,
relevance verdict, legacy collection name). This module never guesses: an unresolved country yields no
country tag and the ambiguity is reported in the evidence list for review.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

#: The canonical tag set, in stable order. A record's tags are always sorted by this order so that two
#: derivations from the same evidence produce byte-identical documents.
TAGS: tuple[str, ...] = ("AI", "HU", "BR", "KE", "VE", "FI", "EU")

#: ISO-3166 alpha-2 codes of EU member states (2026). Used only to decide whether `EU` accompanies a country
#: tag; it is not a statement about the item's subject.
EU_MEMBER_STATES: frozenset[str] = frozenset(
    {
        "AT",
        "BE",
        "BG",
        "CY",
        "CZ",
        "DE",
        "DK",
        "EE",
        "EL",
        "ES",
        "FI",
        "FR",
        "GR",
        "HR",
        "HU",
        "IE",
        "IT",
        "LT",
        "LU",
        "LV",
        "MT",
        "NL",
        "PL",
        "PT",
        "RO",
        "SE",
        "SI",
        "SK",
    }
)

#: Countries this corpus tracks, mapped to their tag. A country outside this map contributes nothing but
#: EU membership, which is deliberate: the tags are a closed set and new countries arrive by decision.
COUNTRY_TAGS: dict[str, str] = {
    "HU": "HU",
    "BR": "BR",
    "KE": "KE",
    "VE": "VE",
    "FI": "FI",
}

#: A detected language that always yields its tag, whatever the topic or country (owner's rule: Finnish
#: always adds FI, Hungarian always adds HU, including non-political content).
LANGUAGE_TAGS: dict[str, str] = {
    "fi": "FI",
    "hu": "HU",
}

#: The member state a language tag stands in for, where the owner's rule makes language sufficient. Used
#: only to decide whether `EU` accompanies the language tag: a Finnish-language AI tutorial is FI + EU + AI
#: even with no recorded country, because the language's political space is an EU member state.
LANGUAGE_MEMBER_STATES: dict[str, str] = {
    "fi": "FI",
    "hu": "HU",
}

#: Languages shared across tracked countries. These never produce a country tag by themselves; they only
#: confirm one that country evidence already established.
SHARED_LANGUAGES: dict[str, tuple[str, ...]] = {
    "pt": ("BR",),
    "es": ("VE",),
}

#: Legacy source-collection names map to the tag they represent. The record keeps the legacy name in
#: `sources[]` for provenance; the tag says what the material is about.
LEGACY_COLLECTION_TAGS: dict[str, str] = {
    "AI26": "AI",
    "HU26": "HU",
    "BR26": "BR",
    "BRAZIL26": "BR",
    "KE24": "KE",
    "VE24": "VE",
    "FI24": "FI",
    "EP24": "EU",
    "EU24": "EU",
    "HU26MOBILE": "HU",
}

#: Sensitivity tiers from the owner's ruling. The tier travels with the record so every stage enforces the
#: right route mechanically instead of trusting that a later stage remembered the rule.
TIER_SENSITIVE = "sensitive"
TIER_NORMAL = "normal"


class TaxonomyError(ValueError):
    """The supplied taxonomy is unusable."""


@dataclass(frozen=True, slots=True)
class Taxonomy:
    """The tag taxonomy, loaded from the private settings file or supplied by a caller/test."""

    tags: tuple[str, ...]
    language_tags: Mapping[str, str]
    shared_languages: Mapping[str, tuple[str, ...]]
    legacy_collections: Mapping[str, str]
    country_tags: Mapping[str, str]

    @classmethod
    def from_mapping(cls, raw: Mapping[str, Any]) -> Taxonomy:
        declared = raw.get("tags") or {}
        if not isinstance(declared, Mapping) or not declared:
            raise TaxonomyError("taxonomy requires a non-empty `tags` mapping")
        names = tuple(str(name) for name in declared)
        unknown = [name for name in names if name not in TAGS]
        if unknown:
            raise TaxonomyError(f"unknown tag(s) in taxonomy: {', '.join(sorted(unknown))}")
        legacy = {
            str(key).upper(): str(value).upper()
            for key, value in (raw.get("legacy_names") or {}).items()
        }
        bad_legacy = {k: v for k, v in legacy.items() if v not in names}
        if bad_legacy:
            raise TaxonomyError(f"legacy names map to undeclared tags: {bad_legacy}")
        return cls(
            tags=names,
            language_tags=dict(LANGUAGE_TAGS),
            shared_languages=dict(SHARED_LANGUAGES),
            legacy_collections=legacy,
            country_tags=dict(COUNTRY_TAGS),
        )


def load_taxonomy(path: str) -> Taxonomy:
    """Load the taxonomy YAML from the private settings file."""
    import yaml  # local import: the package stays importable without PyYAML for minimal installs

    with open(path, encoding="utf-8") as handle:
        raw = yaml.safe_load(handle) or {}
    if not isinstance(raw, Mapping):
        raise TaxonomyError(f"{path} is not a mapping")
    return Taxonomy.from_mapping(raw)


def sensitivity_tier(legacy_collection: str | None, *, taxonomy: Taxonomy | None = None) -> str:
    """Classify a source by the owner's ruling: mobile ethnography is sensitive, scrapers are normal.

    Unknown acquisition methods are treated as **sensitive** until reviewed. Guessing `normal` is the one
    error that cannot be undone by a later stage, because the data has already gone somewhere.
    """
    name = (legacy_collection or "").upper()
    if "MOBILE" in name or name in {"EP24-MOBILE", "MOBILEBACKUP"}:
        return TIER_SENSITIVE
    if name in {
        "EP2024",
        "EP2024V2",
        "EP2024V3",
        "EP2024V4",
        "EP2024RESCRAPER",
        "ENDURE",
        "KENYA",
        "VENEZUELA",
    }:
        return TIER_NORMAL
    return TIER_SENSITIVE


def derive_tags(
    *,
    language: str | None = None,
    countries: Iterable[str] = (),
    ai_relevant: bool = False,
    legacy_collection: str | None = None,
    taxonomy: Taxonomy | None = None,
) -> tuple[list[str], list[dict[str, Any]]]:
    """Derive tags from evidence already on the record, with one evidence row per rule that fired.

    Returns ``(tags, evidence)``. ``tags`` is sorted by the canonical order; ``evidence`` records the rule
    name and the input that produced each tag, so a later reader can tell a derived tag from a guess.
    """
    tax = taxonomy or Taxonomy.from_mapping({"tags": {name: {} for name in TAGS}})
    evidence: list[dict[str, Any]] = []
    found: set[str] = set()

    def add(tag: str, rule: str, value: str) -> None:
        if tag not in tax.tags:
            raise TaxonomyError(f"rule {rule!r} produced undeclared tag {tag!r}")
        if tag not in found:
            found.add(tag)
            evidence.append({"tag": tag, "rule": rule, "value": value})

    if ai_relevant:
        add("AI", "ai_relevance", "relevance_verdict=true")

    lang = (language or "").strip().lower()
    if lang in tax.language_tags:
        # Owner's rule: the language tag applies regardless of politics or country.
        add(tax.language_tags[lang], "language", lang)
        member = LANGUAGE_MEMBER_STATES.get(lang)
        if member and member in EU_MEMBER_STATES:
            # A Finnish-language AI tutorial is FI + EU + AI: the language's political space is a member
            # state, so the EU tag travels with it even when no country was recorded.
            add("EU", "language_member_state", lang)

    seen_countries = []
    for raw_country in countries:
        code = str(raw_country).strip().upper()
        if not code or code in seen_countries:
            continue
        seen_countries.append(code)
        if code in tax.country_tags:
            add(tax.country_tags[code], "country_evidence", code)
        if code in EU_MEMBER_STATES:
            add("EU", "eu_membership", code)

    if lang in tax.shared_languages:
        # Shared language: confirm, never create. Brazilian Portuguese is not Brazil without Brazil.
        for candidate in tax.shared_languages[lang]:
            if candidate in seen_countries:
                add(tax.country_tags.get(candidate, candidate), "shared_language_confirmed", lang)

    if legacy_collection:
        legacy_tag = tax.legacy_collections.get(str(legacy_collection).upper())
        if legacy_tag:
            add(legacy_tag, "legacy_collection", str(legacy_collection).upper())

    order = {name: index for index, name in enumerate(tax.tags)}
    tags = sorted(found, key=lambda name: order.get(name, len(order)))
    return tags, evidence


def apply_tags(
    record: Any,
    *,
    countries: Sequence[str] = (),
    ai_relevant: bool | None = None,
    taxonomy: Taxonomy | None = None,
) -> list[str]:
    """Fill ``record.tags`` from evidence the caller has already established, and return them.

    Kept as a function rather than a model validator on purpose: a validator runs during deserialisation
    too, where the evidence (language detection, relevance verdict) may not be final. Tagging is a
    collection-stage act, and it happens once, explicitly.

    ``countries`` is the union of origin and substantively-discussed countries; a caller that only knows
    one of them should say so rather than let this function infer the other.
    """
    language = getattr(record.content, "language", None)
    legacy = record.legacy.get("collection") if isinstance(record.legacy, Mapping) else None
    if ai_relevant is None:
        ai_relevant = (
            bool(record.legacy.get("ai_relevant")) if isinstance(record.legacy, Mapping) else False
        )
    tags, evidence = derive_tags(
        language=language,
        countries=countries,
        ai_relevant=ai_relevant,
        legacy_collection=legacy,
        taxonomy=taxonomy,
    )
    record.tags = tags
    record.tag_evidence = evidence
    record.legacy.setdefault("sensitivity_tier", sensitivity_tier(legacy))
    return tags
