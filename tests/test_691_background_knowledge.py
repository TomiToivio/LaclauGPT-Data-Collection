"""Background knowledge and entity matching (#691): acquisition with provenance, matching with doubt.

Everything here runs offline: the network is an injected ``fetch`` (or a fixture), so the tests pin
parsing, provenance and idempotency rather than reachability. The live run is a separate, reported
act — a test that needs the internet is a test that fails for the wrong reason.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from laclaugpt_data_collection.background_knowledge import (
    BackgroundFact,
    BackgroundSourceError,
    WIKIPEDIA_LICENSE,
    collect,
    fact_id,
    vaalit_facts,
    wikipedia_facts,
    wikipedia_page,
    write_jsonl,
)
from laclaugpt_data_collection.entity_match import (
    Alias,
    AliasIndex,
    MatchResult,
    normalize_name,
    similarity,
    token_key,
)

WIKI_PAYLOAD = {
    "query": {
        "pages": [
            {
                "title": "Eduskuntavaalit",
                "revisions": [
                    {
                        "revid": 24299799,
                        "timestamp": "2026-10-03T16:24:47Z",
                        "user": "Example",
                        "slots": {
                            "main": {
                                "content": (
                                    "{{Vaalit sivupalkki}}\n"
                                    "'''Eduskuntavaaleilla''' valitaan [[Suomi|Suomen]] "
                                    "[[eduskunta]]an 200 kansanedustajaa. Äänioikeutettuja ovat "
                                    "kaikki 18 vuotta täyttäneet Suomen kansalaiset.<ref>x</ref>\n"
                                    "== Vaalipiirit ==\n"
                                    "Suomessa on 13 [[vaalipiiri]]ä.\n"
                                    "== Historia ==\n"
                                    "Ensimmäiset vaalit pidettiin 1907.\n"
                                )
                            }
                        },
                    }
                ],
            }
        ]
    }
}

VAALIT_HTML = """<!doctype html><html><head><title>Eduskuntavaalit - Vaalit</title></head>
<body><main>
<h2>Eduskuntavaalit</h2>
<p>Eduskuntavaaleissa valitaan 200 kansanedustajaa. Vaalit järjestetään joka neljäs vuosi, ja
äänioikeus on kaikilla 18 vuotta täyttäneillä Suomen kansalaisilla.</p>
<h3>Tulokset</h3>
<p>Puolueiden voimasuhteita voi tarkastella tilastotaulukoista.</p>
<a href="/documents/5430845/Taulukko.pdf">Eduskuntavaalit 1907–</a>
<a href="/cdn-cgi/l/email-protection">[email&#160;protected]</a>
</main></body></html>"""


def _fetch_map(mapping: dict[str, str]):
    def fetch(url: str, timeout: float = 30.0):
        for fragment, body in mapping.items():
            if fragment in url:
                return body, 200
        raise BackgroundSourceError(f"unexpected url: {url}")

    return fetch


# --------------------------------------------------------------------- wikipedia

def test_a_page_carries_the_revision_that_identifies_it():
    page = wikipedia_page("Eduskuntavaalit", fetch=_fetch_map({"fi.wikipedia.org": json.dumps(WIKI_PAYLOAD)}))
    assert page["revision_id"] == "24299799"
    assert page["timestamp"].startswith("2026-10-03")
    assert "Eduskuntavaaleilla" in page["wikitext"]


def test_facts_record_authority_licence_revision_and_language():
    facts = wikipedia_facts(
        "Eduskuntavaalit", fetch=_fetch_map({"fi.wikipedia.org": json.dumps(WIKI_PAYLOAD)})
    )
    assert facts, "the page must produce at least one fact"
    for fact in facts:
        assert fact.authority == "wikipedia-fi"
        assert fact.license == WIKIPEDIA_LICENSE
        assert fact.revision_id == "24299799"
        assert fact.language == "fi"
        assert fact.source_url == "https://fi.wikipedia.org/wiki/Eduskuntavaalit"
        assert fact.retrieved_at


def test_markup_never_reaches_the_fact_text():
    facts = wikipedia_facts(
        "Eduskuntavaalit", fetch=_fetch_map({"fi.wikipedia.org": json.dumps(WIKI_PAYLOAD)})
    )
    lead = next(f for f in facts if f.kind == "statement")
    assert "{{" not in lead.text and "[[" not in lead.text and "<ref" not in lead.text
    assert "Eduskuntavaaleilla valitaan Suomen eduskuntaan 200 kansanedustajaa" in lead.text


def test_sections_and_linked_entities_are_separate_fact_kinds():
    facts = wikipedia_facts(
        "Eduskuntavaalit", fetch=_fetch_map({"fi.wikipedia.org": json.dumps(WIKI_PAYLOAD)})
    )
    kinds = {f.kind for f in facts}
    assert {"statement", "structure", "entity-link"} <= kinds
    assert any(f.object == "Vaalipiirit" for f in facts if f.kind == "structure")
    assert any(f.object == "eduskunta" for f in facts if f.kind == "entity-link")


def test_the_same_revision_produces_the_same_ids():
    fetch = _fetch_map({"fi.wikipedia.org": json.dumps(WIKI_PAYLOAD)})
    first = [f.fact_id for f in wikipedia_facts("Eduskuntavaalit", fetch=fetch)]
    second = [f.fact_id for f in wikipedia_facts("Eduskuntavaalit", fetch=fetch)]
    assert first == second


def test_a_new_revision_is_a_new_fact_not_an_edit():
    older = fact_id("wikipedia", "Eduskuntavaalit", "states", "sanamuoto")
    newer = BackgroundFact(
        subject="Eduskuntavaalit",
        predicate="states",
        object="sanamuoto",
        source="wikipedia",
        authority="wikipedia-fi",
        source_url="https://fi.wikipedia.org/wiki/Eduskuntavaalit",
        revision_id="24299800",
        license=WIKIPEDIA_LICENSE,
    )
    # The id is derived from the statement, and the revision travels with the fact, so a
    # re-collect that finds identical wording is idempotent and a rewording is a new fact.
    assert newer.fact_id == older
    assert newer.revision_id == "24299800"


# --------------------------------------------------------------------- vaalit.fi

def test_the_ministry_page_yields_prose_blocks_and_document_links():
    facts = vaalit_facts(fetch=_fetch_map({"vaalit.fi": VAALIT_HTML}))
    assert any(f.kind == "statement" and "200 kansanedustajaa" in f.object for f in facts)
    assert any(f.kind == "structure" and f.object == "Tulokset" for f in facts)
    documents = [f for f in facts if f.kind == "document-link"]
    assert documents and documents[0].object.endswith("<https://vaalit.fi/documents/5430845/Taulukko.pdf>")
    assert all(f.authority == "oikeusministerio" for f in facts)
    assert all(f.http_status == "200" for f in facts)


def test_short_navigation_noise_is_dropped_but_headings_survive():
    facts = vaalit_facts(fetch=_fetch_map({"vaalit.fi": VAALIT_HTML}))
    # The 60-character floor is for prose; it must not erase section titles.
    assert all(len(f.text) >= 60 for f in facts if f.kind == "statement")
    assert any(f.object == "Tulokset" for f in facts if f.kind == "structure")


def test_a_foreign_host_is_refused_before_any_request():
    with pytest.raises(BackgroundSourceError, match="not allowed"):
        vaalit_facts("https://example.org/eduskuntavaalit", fetch=_fetch_map({}))


def test_an_unparseable_source_raises_instead_of_returning_nothing():
    with pytest.raises(BackgroundSourceError, match="non-JSON"):
        wikipedia_page("Eduskuntavaalit", fetch=lambda url, timeout=30: ("<html>502</html>", 200))


def test_a_missing_page_is_reported_by_name():
    payload = {"query": {"pages": [{"title": "X", "missing": True}]}}
    with pytest.raises(BackgroundSourceError, match="not found"):
        wikipedia_page("X", fetch=lambda url, timeout=30: (json.dumps(payload), 200))


def test_collect_dispatches_and_refuses_an_unknown_source():
    facts = collect(source="vaalit", fetch=_fetch_map({"vaalit.fi": VAALIT_HTML}))
    assert facts
    with pytest.raises(BackgroundSourceError, match="unknown background source"):
        collect(source="blog", fetch=_fetch_map({}))


# --------------------------------------------------------------------- writer

def test_jsonl_output_is_deduplicated_and_private(tmp_path: Path):
    fetch = _fetch_map({"fi.wikipedia.org": json.dumps(WIKI_PAYLOAD)})
    facts = wikipedia_facts("Eduskuntavaalit", fetch=fetch)
    target = tmp_path / "out" / "facts.jsonl"

    report = write_jsonl(facts + facts, target)

    lines = target.read_text(encoding="utf-8").splitlines()
    assert report["facts"] == len(lines) == len({f.fact_id for f in facts})
    assert target.stat().st_mode & 0o777 == 0o600
    row = json.loads(lines[0])
    # The keys the Step 4 reader (#797) selects: label, text, claim, source_url, authority,
    # retrieved_at. Keeping them on the JSONL row means JSONL → graph → prompt needs no mapping.
    for key in ("label", "claim", "text", "source_url", "authority", "retrieved_at", "fact_id"):
        assert key in row


# --------------------------------------------------------------------- entity matching

def test_normalisation_ignores_case_punctuation_and_hyphens():
    assert normalize_name("Kansallinen Kokoomus") == normalize_name("kansallinen kokoomus")
    assert normalize_name("  Perussuomalaiset. ") == normalize_name("perussuomalaiset")
    assert normalize_name("Vasemmisto-liitto") == "vasemmisto liitto"


def test_a_finnish_case_ending_is_one_signal_and_does_not_depend_on_token_order():
    from laclaugpt_data_collection.entity_match import stem_key

    assert stem_key("vaalipiiriä") == stem_key("vaalipiiri")
    # the asymmetry that makes naive suffix stripping look broken on person names
    assert token_key("Mari Rantanen") == token_key("Rantanen Mari")


def test_token_order_does_not_matter():
    assert token_key("Mari Rantanen") == token_key("Rantanen Mari")
    assert similarity("Mari Rantanen", "Rantanen Mari") == 1.0


def test_a_typo_still_matches():
    index = AliasIndex.from_records(
        [{"id": "party:ps", "label": "Perussuomalaiset", "aliases": ["PS"]}]
    )
    result = index.match("perusuomalaiset")
    assert result.decision == "match"
    assert result.best is not None and result.best.canonical_id == "party:ps"
    assert 0.8 < result.best.score < 1.0


def test_an_exact_alias_is_a_full_match():
    index = AliasIndex.from_records(
        [{"id": "party:kok", "label": "Kansallinen Kokoomus", "aliases": ["Kokoomus", "KOK"]}]
    )
    result = index.match("kok")
    assert result.decision == "match"
    assert result.best.canonical_id == "party:kok"
    assert result.best.score == 1.0


def test_two_plausible_entities_are_ambiguous_not_a_coin_flip():
    # The mechanism, isolated: with two candidates above the threshold and inside the
    # margin, the answer is a question for the researcher, not the higher score.
    index = AliasIndex.from_records(
        [
            {"id": "org:a", "label": "Vasemmistoliitto"},
            {"id": "org:b", "label": "Vasemmistonuoret"},
        ]
    )
    result = index.match("vasemmistol", threshold=0.4, margin=0.5)
    assert result.decision == "ambiguous"
    assert len(result.candidates) == 2


def test_a_clear_winner_beats_a_distant_runner_up():
    index = AliasIndex.from_records(
        [
            {"id": "org:a", "label": "Vasemmistoliitto"},
            {"id": "org:b", "label": "Vasemmistonuoret"},
        ]
    )
    result = index.match("vasemmistol", threshold=0.4, margin=0.02)
    assert result.decision == "match"
    assert result.runner_up is not None and result.runner_up.score < result.best.score


def test_something_unrelated_gets_no_suggestion():
    index = AliasIndex.from_records([{"id": "party:kok", "label": "Kansallinen Kokoomus"}])
    result = index.match("Mikkelin toripäivä")
    assert result.decision == "none"
    assert isinstance(result, MatchResult)


def test_a_match_is_always_only_a_suggestion():
    index = AliasIndex.from_records([{"id": "p", "label": "SDP"}])
    assert index.match("SDP").suggestion_only is True
    assert index.match("SDP").as_dict()["suggestion_only"] is True


def test_one_candidate_per_entity_even_with_many_aliases():
    index = AliasIndex.from_records(
        [{"id": "party:kok", "label": "Kansallinen Kokoomus", "aliases": ["Kokoomus", "KOK", "Kok."]}]
    )
    result = index.match("kokoomu")
    assert len({c.canonical_id for c in result.candidates}) == 1


def test_an_empty_index_or_query_abstains():
    assert AliasIndex().match("kokoomus").decision == "none"
    index = AliasIndex([Alias(canonical_id="x", label="X")])
    assert index.match("   ").decision == "none"
