# Background knowledge for RAG: the ontology, the sources and the boundary (#691)

Step 4 can cite background facts (`multimodality/rag_context.py`, #797). This document says what a
background fact **is**, where it may come from, and what the graph is allowed to contain. It is a
Collection document because Collection acquires and normalises the facts; Analysis owns the graph and
the retrieval.

## 1. What this layer is, and is not

The corpus is what a politician said. The background layer is what a reader needs in order to know
what those words refer to: which election, which institution, which party, which constituency, which
office. It is **not** an ideological classification, not a claim about any person's motives, and not a
substitute for the analysis — a Step 4 reading that cites it must still show its work in the material.

Two rules follow, and both are enforceable in code:

- **Wikipedia is secondary, not ground truth.** Every Wikipedia fact carries its revision id, so a
  reader can see the exact sentence the model was shown. A correction is a new fact, not an edit of
  the old one.
- **The graph is a projection, not a record.** MongoDB keeps the canonical records; the graph can be
  rebuilt from the JSONL this module emits. Losing the graph must cost nothing but a re-load.

## 2. The fact

One row of `data/ai26_background/*.jsonl`, and one node in the graph:

| field | meaning | example |
|---|---|---|
| `fact_id` | stable hash of (source, subject, predicate, object) | `bg:6f1c…` |
| `subject` | the entity the statement is about | `Eduskuntavaalit` |
| `predicate` | a closed verb from the list below | `states` |
| `object` | the statement or the target entity | `…valitaan 200 kansanedustajaa` |
| `kind` | `statement` \| `structure` \| `entity-link` \| `document-link` | `statement` |
| `source` | `wikipedia` \| `vaalit.fi` \| `manual-review` | `wikipedia` |
| `authority` | who is answerable for it | `oikeusministerio` |
| `source_url` | citable URL | `https://vaalit.fi/eduskuntavaalit` |
| `revision_id` | Wikipedia revision, empty otherwise | `24299799` |
| `published` | source's own date | `2026-10-03T16:24:47Z` |
| `retrieved_at` | when this collector read it | `2026-12-08T19:12:04Z` |
| `license` | `CC BY-SA 4.0` \| `public-sector information` | |
| `language` | ISO 639-1 | `fi` |
| `method` | `EXTRACTED` \| `DERIVED` \| `MANUAL` | `EXTRACTED` |
| `text` | the human-readable sentence, clipped | |
| `http_status` | what the source answered | `200` |

`label` and `claim` are emitted alongside because they are the two fields the Step 4 reader selects;
keeping them on the row means JSONL → graph → prompt needs no translation.

### Predicates (closed list)

`states`, `has-section`, `links-to`, `publishes`, `part-of`, `holds-office`, `nominated-in`,
`contested`, `member-of`, `alias-of`.

A closed list is the point: an open predicate turns every extractor's phrasing into a new edge type,
and a graph with 200 edge types cannot be queried by anyone.

## 3. The graph shape Analysis loads

```cypher
// node per fact, node per entity; the fact carries its own provenance
(:BackgroundFact {fact_id, claim, text, kind, method, authority, source_url,
                  revision_id, published, retrieved_at, license, language})
(:Entity {entity_id, label, kind})          // party | person-role | institution | election | constituency
(:Source {source_id, authority, url})

(:BackgroundFact)-[:ABOUT]->(:Entity)
(:BackgroundFact)-[:FROM]->(:Source)
(:Entity)-[:PART_OF|HOLDS_OFFICE|NOMINATED_IN|CONTESTED]->(:Entity)
(:Entity)-[:ALIAS_OF]->(:Entity)            // only ever written after a reviewed merge
```

Everything reaches the graph as `MERGE` on `fact_id` / `entity_id`: a re-collect of an unchanged
revision is a no-op, and a new revision adds a fact beside the old one rather than overwriting it.

**Edges carry `method`.** `EXTRACTED` (the source says it) and `INFERRED` (the loader resolved it) are
different claims, and a graph that mixes them silently turns retrieval into assertion.

## 4. Sources, and what each may contribute

| source | allowed | refused |
|---|---|---|
| `vaalit.fi` (Ministry of Justice) | election pages, result tables, linked official documents | nothing else on the domain; no scraping of personal data |
| `fi.wikipedia.org` (CC BY-SA 4.0) | lead sentence, section titles, internal links to entities | article bodies as evidence; any sentence presented without its revision |
| Eduskunta open data, ParliamentSampo, Wikidata, Statistics Finland | after their own adapter exists, with the same fact shape | before it exists — no "temporary" scraping |
| `manual-review` | a researcher's correction, with reviewer and date | anything unreviewed |

The allowlist lives in `background_knowledge.ALLOWED_HOSTS` and is checked before a request, so a
config change cannot widen it by accident.

## 5. What is never in this layer

- Ordinary citizens, private individuals, or any personal data beyond a public role.
- EP24 or any restricted case (the graph is AI26-only, enforced by the reader's graph name).
- Ideological labels, "populism scores", or party positions on a scale. Those are analysis results,
  which is why they belong to the analysis record and its provenance, not to a background fact.
- Article bodies, full texts or PDFs: URLs and claims, not copies.

## 6. Entity normalization

`entity_match.py` returns a **suggestion with an abstention**: `match`, `ambiguous` or `none`, plus
candidates with scores, and `suggestion_only: true` on every result. It normalises orthography,
compares by character similarity, token overlap, Finnish stem and prefix containment, and refuses when
the best score is below the threshold or a second candidate is within the margin.

What it deliberately does not do: merge. `Kokoomus` and `Kansallinen Kokoomus` are one party *because a
codebook says so*, in an `alias` row a human approved; the matcher's job is to propose that row.

Known limit, measured: Finnish consonant gradation (`kokoomus` ~ `kokoomuksen`, s→ks) defeats suffix
stripping, which is why aliases — not stemming — are the mechanism that must carry those pairs.

## 7. Running it

```sh
cd ~/repos/LaclauGPT-Data-Collection
.venv/bin/python -m laclaugpt_data_collection.background_knowledge \
  --source wikipedia --title Eduskuntavaalit \
  --out data/ai26_background/wikipedia_eduskuntavaalit.jsonl

.venv/bin/python -m laclaugpt_data_collection.background_knowledge \
  --source vaalit --out data/ai26_background/vaalit_eduskuntavaalit.jsonl
```

`--dry-run` fetches and reports without writing. Output is JSONL, mode 0600, under `data/` — never
committed. Analysis reads it as the `--context-fixture` input until the graph load lands.

## 8. Open decisions (not made here)

1. **Which entities enter the codebook first** — parties and elections are uncontroversial; individual
   politicians need #691's account-collection rule before any per-person node exists.
2. **Refresh cadence.** A daily Wikipedia re-read costs nothing but produces a new revision id for
   every edit; weekly is probably right, and that is a sampling decision.
3. **Whether a fact may be cited in a manuscript.** That is Tomi's call per manuscript, and nothing in
   this layer presumes it.
