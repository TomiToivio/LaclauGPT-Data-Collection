---
document: docs/LEGISLATIVE_SOURCE_ONTOLOGY_FIT.md
status: research assessment — no implementation
issue: "#714"
sources_checked: 2026-12-09
method: live probes (SPARQL, HTTP API, repository schema) from NooPunk; nothing downloaded in bulk
owner: Tomi Toivio
---

# Legislative source ontologies, and how they fit our graph and database

Assessment for #714. Before writing a collector, the question is what each source's own model actually
says, because the collection layer only has to **preserve** it — the graph layer has to **read** it later
without inventing a second ontology.

Read this with `docs/DISCOURSE_GRAPH_SCHEMA.md` (hub), `docs/RDF_APPLICATION_PROFILE.md` (hub),
`schemas/collection-context.jsonld` and `schemas/collection-shapes.ttl` (this repository) beside it.

## 1. What was checked, and how

| Source | Probe | Result |
|---|---|---|
| ParliamentSampo | `SELECT ?c (COUNT(*) AS ?n) WHERE { ?s a ?c } GROUP BY ?c` against `https://ldf.fi/semparl/sparql` | 629 distinct classes in the endpoint |
| ParliamentSampo | predicates of `semparl:Speech` instances | 30 predicates, counted (§2.1) |
| Eduskunta | `/api/v1/tables/`, then `/api/v1/tables/{name}/rows?rowCount=2` | 19 tables; row envelope and 23 columns for `SaliDBPuheenvuoro` (§2.3) |
| EP Open Data | `/api/v2/meps`, `/corporate-bodies`, `/plenary-session-documents`, `context.jsonld` | JSON-LD; 21 namespaces in the context (§2.2) |
| ParlaMint | `clarin-eric/parla-clarin` repository and `Schema/` | TEI customisation only; repository declares **no licence** (§2.4) |
| POHTIVA | `fsd.tuni.fi/pohtiva/` and `/haku` | 1 586 programmes, 1880–2025, 96 parties; **no machine endpoint verified** (§2.5) |

Nothing was bulk-downloaded. Counts are from the live endpoints on 9 December 2026 and will drift.

## 2. The five models

### 2.1 ParliamentSampo — RDF, own namespace, reification by `rdf:Statement`

The endpoint is a full RDF graph in `http://ldf.fi/schema/semparl/` with a `linguistics/` sub-namespace and a
portal namespace. The largest classes, with counts:

| Count | Class |
|---|---|
| 1 052 782 | `semparl:Speech` |
| 948 149 | `semparl:linguistics/NamedEntity` |
| 272 734 | `semparl:Interruption` |
| 129 546 | `semparl:Item` |
| 69 914 | `rdf:Statement` |
| 38 467 | `semparl:FinancialMotion` · 38 319 `skos:Concept` · 24 506 `bioc:Actor_Role` |
| 20 022 | `semparl:GovernmentProposal` |
| 16 021 | `semparl:Distance` |
| 14 043 | `semparl:PlenarySession` · `semparl:Transcript` |
| 11 263 | `semparl:Timespan` · 10 558 `semparl:PositionOfTrust` |

`semparl:Speech` predicates are rich and *parliamentary*, not discourse-theoretical: `speaker` (1 040 599),
`party` (1 035 200), `item` (1 034 094), `groupOfSpeaker` (1 027 585), `parliamentaryRole` (1 005 212),
`content`, `diary`, `speechType`, `yearOfSpeech`, `orderNumber`, `plenarySession`, `roleGivenInSource`,
`speakerAsInSource`, `endDate`, `dcterms:date`, `skos:prefLabel`.

Two things in the same graph are **not** parliamentary data and must not be imported as if they were:

- `parliamentsampo-portal/facet_*` (e.g. `facet_annif_subject`, 3 906 104 triples; `facet_parliamentary_session`,
  1 052 782) — portal presentation facets, one per speech because they exist to drive the UI.
- `semparl/linguistics/annif_subject` (2 982 099) and `linguistics/eks_category` (1 361 574) — **machine-produced
  subject indexing** (Annif) and a category classification, not human coding.

Speech URIs are minted by the project (`…/semparl/s1907_1_001_002`); items are `…/semparl/items/i190711`. No
Eduskunta numeric identifier appeared in the sample, so **joining to the official API is not an id join** —
it is a match on session, date, order and speaker, i.e. exactly the situation #714 anticipates with its
"one system of record per period" rule.

Licence: the system paper is **CC BY 4.0** (Crossref, `10.3233/SW-243683`); the dataset's own terms are
recorded per item at import, per requirement 2 of the issue.

### 2.2 EP Open Data API — JSON-LD over ELI, with an EP vocabulary

API v2 serves JSON-LD whose context (`/api/v2/context.jsonld`, 286 keys) declares 21 namespaces: `eli`,
`eli-dl`, `epvoc`, `euvoc`, `adms`, `org`, `skos`, `vcard`, `dcterms`, `dcat`, `locn`, `prov`, `foaf`,
`person`, `rdf(s)`, `xsd`, `owl`, `vann`, plus `@base https://data.europarl.europa.eu/`.

Identifiers are path-based and resolvable: `person/1`, `org/1` (an `Organization` classified
`def/ep-entities/COMMITTEE_PARLIAMENTARY_STANDING`), `eli/dl/doc/CRE-10-2024-07-16` (a `Work` classified
`def/ep-document-types/CRE_PLENARY`). Entities carry `@type` in the JSON-LD sense, so a record can be mapped
to `schema:Person` / `schema:Organization` / `schema:CreativeWork` almost mechanically.

Not every guessed endpoint exists — `/api/v2/activities` returns 404 — so the collector must read the API's
own documentation rather than infer paths. Multi-language: labels and texts arrive per language, which means
`content.language` has to be set from the payload, not from the request.

### 2.3 Eduskunta open data — relational tables, Finnish columns, opaque keys

`/api/v1/tables/` lists 19 tables: `Attachment`, `AttachmentGroup`, `HetekaData`, `MemberOfParliament`,
`PrimaryKeys`, `SaliDBAanestys`, `SaliDBAanestysAsiakirja`, `SaliDBAanestysEdustaja`, `SaliDBAanestysJakauma`,
`SaliDBAanestysKieli`, `SaliDBIstunto`, `SaliDBKohta`, `SaliDBKohtaAanestys`, `SaliDBKohtaAsiakirja`,
`SaliDBMessageLog`, `SaliDBPuheenvuoro`, `SaliDBTiedote`, `SeatingOfParliament`, `VaskiData`.

Rows come back as a column-oriented envelope:

```json
{"page": 0, "perPage": 100, "hasMore": true, "tableName": "SaliDBPuheenvuoro",
 "columnCount": 23, "columnNames": [...], "rowData": [[...], ...]}
```

`SaliDBPuheenvuoro` (speech turns) has 23 columns, and they are the whole model:

`Id`, `IstuntoTekninenAvain` (`"2014/257"`), `KohtaTekninenAvain` (`"ivPpx05s5hadgIm"`), `TekninenAvain`
(`"v7N7G2LkF4Voreb"`), `Jarjestys` (timestamp), `PVTyyppi`, `henkilonumero` (integer MP id, e.g. 920),
`Etunimi`, `Sukunimi`, `Sukupuoli`, `PyyntoTapa`, `PyyntoAika`, `XmlData`, `Created`, `Modified`,
`RyhmaLyhenneFI`, `RyhmaLyhenneSV`, `Puhunut`, `JarjestysNro`, `ADtunnus`, `MinisteriysFI`, `MinisteriysSV`,
`Imported`.

Consequences that matter downstream:

- **No ontology.** There is no vocabulary to reuse and nothing to map to; the mapping table has to be
  written by us, column by column.
- **Denormalised identity.** The speaker's name, gender and party are copied into the speech row, so the same
  person appears in many rows with no person URI. `henkilonumero` is the only stable person key.
- **Opaque keys.** `TekninenAvain` and `KohtaTekninenAvain` are stable per-record keys but carry no meaning;
  `IstuntoTekninenAvain` is a readable session key (`year/number`).
- **Paging is perPage/page, not rowCount.** `?rowCount=2` returned 100 rows with `perPage: 100`; a collector
  that trusts `rowCount` will silently take everything and think it took two.
- **`XmlData` is empty** in the sample rows, so the structured payload is not in this table.

### 2.4 ParlaMint / Parla-CLARIN — TEI XML, no RDF, no licence in the schema repository

`clarin-eric/parla-clarin` holds the Parla-CLARIN TEI customisation: `Schema/parla-clarin.odd` plus generated
`.rng`, `.xsd`, `.dtd`, `.sch`. There is no RDF mapping in that repository, and the repository declares
**no licence** (`license: none` in the GitHub API) — which is a different thing from the corpora's own
licences, exactly as the issue warns.

So ParlaMint is a *document format*, not an ontology: speaker identity lives in TEI `@xml:id` and header
metadata, and each national corpus carries its own terms. The value is comparable text and structure across
17 parliaments; the cost is that every join back to a national registry is a name/session match.

### 2.5 POHTIVA — a text archive with no verified machine interface

The front page states the corpus: **1 586 political programmes, 1880–2025, 96 parties**, classified as
general, electoral and special programmes. The pages I could reach render navigation only; `/haku` with a
plain query returned HTTP 400, and the static JavaScript holds no API base. **No machine-readable endpoint or
document identifier format was verified from here**, so the honest statement is: intake requires either
driving the rendered pages or an FSD data request, and the programme identifier scheme is unknown until one
of those is done.

## 3. What our graph actually expects

From `docs/DISCOURSE_GRAPH_SCHEMA.md` and `knowledge_graph.py` (Data-Analysis):

- **Node kinds:** `document`, `actor`, `signifier`/`concept`, `discourse`, `formation`, `collective_subject`,
  `frontier`, `affect`, `discursive_role_assignment`, `evidence`.
- **Relations:** `AUTHORS`, `MENTIONS_SIGNIFIER`, `ARTICULATES`, `EQUIVALENT_TO`, `DIFFERENTIATED_FROM`,
  `ANTAGONISTIC_TO`, `ORGANIZES`, `HAS_DISCURSIVE_ROLE`, `CANDIDATE_IN`, `CANDIDATE_FORMATION`, `CONSTRUCTS`,
  `MEMBER_OF_US`, `FRONTIER_AGAINST`, `ANTAGONISTIC_FRONTIER`, `INVESTED_BY`, `SUPPORTED_BY`.
- **Two classifying fields carry the whole epistemic distinction** (`knowledge_graph.py:30-31`):
  `AssertionKind = empirical | coded | model-derived | graph-statistical`, and
  `Layer = source | laclau | dna | sna | cross-layer`.
- Every node and edge carries `GraphProvenance` (source id/url, run, method, model, codebook, evidence).
- The RDF profile rule: reuse `schema.org`, `dcterms`, `prov`, `oa`, `skos`; mint `laclaugpt:` **only** for
  discourse-theoretical semantics; represent an edge as an explicit `laclaugpt:Articulation` resource.

The decisive point: **the graph is a projection over analysis, not an import target for source data.** A
parliamentary database does not become a discourse graph by being loaded. What it can populate is the
`source` layer — documents, actors and their dates — and only after coding does anything Laclauian appear.

## 4. Mapping decisions

| Source element | Fits as | Layer / assertion | Decision |
|---|---|---|---|
| `semparl:Speech` | `document` node, `uri` = the semparl URI | `source` / `empirical` | **reuse the URI**; never re-mint an id for a speech that already has one |
| `semparl:speaker`, `party`, `groupOfSpeaker` | `actor` node + actor properties | `source` / `empirical` | reuse; party is a property of the actor **at a time**, so keep the session date on the edge or in properties |
| `semparl:item`, `plenarySession` | grouping metadata on the document | `source` / `empirical` | **not** graph nodes unless a question needs them; `isPartOf` in the record is enough |
| `rdf:Statement` (69 914) | parliament's own statement reification | — | **do not map** to `laclaugpt:Articulation`. Same RDF pattern, opposite semantics: theirs reifies a parliamentary proposition, ours reifies an interpretive claim with evidence and review state |
| `linguistics/annif_subject` | topic link, if used at all | `source` / **`model-derived`** | usable as *retrieval aid* only; must never appear as a coded claim or as a `MENTIONS_SIGNIFIER` edge from our analysis |
| `parliamentsampo-portal/facet_*` | — | — | **ignore** — presentation artefacts |
| EP `eli/dl/doc/…` (`Work`) | `document` node, `uri` = ELI URI | `source` / `empirical` | reuse; ELI is the mature vocabulary the RDF profile prefers |
| EP `person/N`, `org/N` | `actor` node | `source` / `empirical` | reuse; `def/ep-entities/*` classifications go into properties, not into new node kinds |
| Eduskunta `SaliDBPuheenvuoro` row | `document` node (one speech turn) | `source` / `empirical` | **mint** a URI (no source URI exists), keep `Id`, `TekninenAvain`, `IstuntoTekninenAvain` in `native_ids` |
| Eduskunta `henkilonumero` | actor external id | `source` / `empirical` | keep as a property; actor identity is resolved in Context Memory, not here |
| ParlaMint sentence/speech | `document` node + `EvidenceSpan` offsets | `source` / `empirical` | text is the value; `@xml:id` is corpus-local, so it enters `native_ids`, never the graph `uri` |
| POHTIVA programme | `document` node (text + party + date) | `source` / `empirical` | until an identifier scheme is verified, the id is a hash of the retrieved text — recorded as a known weakness |

## 5. Two structural gaps this exercise exposes

**5.1 There is no identity relation in the graph.** The relation list has no `SAME_AS` / `EXACT_MATCH`.
That is correct by design — identity resolution belongs to Context Memory (#160, #163, #833), and adding a
`SAME_AS` edge to the discourse graph would silently turn an entity-resolution decision into a discourse
claim. The consequence for #714 is a hard rule: **one document per system of record.** When Eduskunta and
ParliamentSampo describe the same speech, the record keeps *both* ids in `native_ids`, the graph has *one*
document node, and the equivalence is a Context Memory assertion with its method recorded — never a second
document node and never a `SAME_AS` edge in the projection.

**5.2 `CanonicalSourceRecord.identity` is `source_url`.** `canonical.py` normalises the URL and uses it as
the record identity. For a source that has no per-record URL (Eduskunta rows, POHTIVA programmes) this means
minting a URI is not cosmetic: it *is* the identity. The minting scheme has to be decided once, in the
collector, and recorded — `https://laclaugpt.org/id/{study}/{source}/{native_key}` with the API coordinates
in `provenance` and the source keys in `native_ids`.

## 6. Where each record lives

| Layer | Store | Content |
|---|---|---|
| Canonical record | MongoDB, `CanonicalSourceRecord` | `source_url` (= identity), `native_ids` (all source ids), `text`, `created_at`, `collection_method`, `collector`, `provenance` (endpoint, params, snapshot/version) |
| Reference metadata | same document | party, role, committee, session, language — as source-declared facts |
| Analytical objects | analysis store | statements, signifiers, articulations — only after coding |
| Graph projection | `AnalyticalGraph` (GraphML / graph store) | nodes and edges with `layer` and `assertion_kind`; `source`-layer nodes carry the source URI |

The rule that keeps this honest: **a parliamentary field never becomes a graph edge.** Party membership is a
property of an actor at a date, not an `ARTICULATES` relation, and a committee report is a document, not a
`discourse` node.

## 7. Risks recorded now so they are not discovered later

1. **Machine subjects look like data.** Annif and `eks_category` are model outputs with no human review; in
   our vocabulary they are `model-derived`. Anyone retrieving "AI-related speeches" from ParliamentSampo by
   subject gets a machine classifier's opinion, which is a *sampling* decision to be recorded, not a finding.
2. **Two systems of record, one speech.** Without the rule in §5.1 the corpus will contain the same speech
   twice with different ids and different text normalisation.
3. **Licence per item, not per repository.** Parla-CLARIN's schema repository declares no licence; ParlaMint
   corpora differ; POHTIVA is FSD terms; semi-official APIs have their own terms.
4. **Paging and identity traps** in the official API: `rowCount` is ignored (perPage is 100), and
   `identity` is the URL. A collector that gets either wrong produces silent duplicates.
5. **POHTIVA is unverified on machine access** — it may need a request to FSD rather than a collector.

## 8. What this changes in #714's plan

The issue's acceptance list stands. This assessment only sharpens three items:

- The **system-of-record decision** has a consequence beyond deduplication: it decides which URI becomes the
  graph node's `uri`, and therefore which snapshot a published figure can be traced to.
- The **50-item sample** should include at least one speech that exists in *both* Eduskunta and
  ParliamentSampo, so the id-equivalence record is exercised, not assumed.
- The **"metadata capabilities" note** has a concrete content list: parliamentary structure (party, role,
  session, item) is reliable; speaker identity across sources is not; subject/topic fields are machine-made
  and must be labelled.

## 9. What this document does not claim

- It does not claim a ParlaMint RDF mapping exists (none was found in the schema repository) nor that
  POHTIVA has an API (none was verified).
- It does not claim ParliamentSampo's `semparl` model is stable; the counts are a snapshot of
  9 December 2026 and the vocabulary is the project's own.
- It proposes no collector code and changes no locked stage.

LaclauGPT

---

**Editing regime: HUMAN-IN-THE-LOOP.** This document is collaboratively written and maintained by a
collective-intelligence assemblage consisting of Tomi Toivio (tomi.toivio@helsinki.fi) + LaclauGPT +
Language + Internet. Human participants retain agency, editorial authority and responsibility.
AI-assisted contributions are attributed to LaclauGPT.
