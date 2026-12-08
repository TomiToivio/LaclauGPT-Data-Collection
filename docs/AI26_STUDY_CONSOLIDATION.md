# AI26 study consolidation: one study, three global arenas, a Finnish sampling stream

**Issue:** [#666](https://github.com/TomiToivio/LaclauGPT-Data-Collection/issues/666), extending the
consolidation decision in [#614](https://github.com/TomiToivio/LaclauGPT-Data-Collection/issues/614).
**Status:** configuration and documentation only. No production cutover, no historical migration, no
live counts claimed in this document.

---

## 1. The decision this document implements

**AI26 is the only active study.** Former FI27 is a *Finnish political communication sampling
stream* inside AI26 — not a separate project, not a separate codebook lineage, not a separate
handoff contract.

What that does **not** mean:

- existing `project_id: fi27` records are not rewritten, relabelled or deleted;
- the FI27 discovery terms are not discarded — they are preserved verbatim and referenced by the
  stream declaration;
- FI27 is not redefined as "AI26 arena = parliamentary". Parliament is an arena; Finnish is a
  geography and a language. A Finnish parliamentary record carries both, and they stay separable.

The paper (§4.1) is explicit that the arenas are analytical and that the initial scope is weighted
towards the US, the EU and Finland — a sampling limitation, not a claim about global representation.
This consolidation makes that weighting a declared property of one study rather than an accident of
which collector happened to run.

## 2. Inventory of AI26 configuration across repositories

Measured 2026-12-08 from the local checkouts. "Version" is the identifier the file itself declares;
where two artifacts both call themselves *the AI26 codebook*, they are different classes of object
and this table is the reconciliation.

| Repo | Path | Class | Declared version / id | Owner |
|---|---|---|---|---|
| Collection | `configs/studies/ai26.collection-codebook.yaml` | collection sampling codebook (what may be collected, and why) | `ai26-collection-v3` (→ **v4** in this change) | Collection |
| Collection | `configs/studies/fi27.collection-codebook.yaml` | Finnish sampling stream terms | `fi27-collection-v1` | Collection |
| Collection | `configs/studies/ai26.example.yaml` | runtime study-config **template** (502 lines) | schema `1` | Collection |
| Analysis | `codebooks/public/ai26_v2.yaml` | analysis coding codebook (what may be coded) | `ai26-public-v2`, dated 2026-09-18 | Analysis |
| Visualization | `configs/projects/ai26.yaml` | dashboard project binding | `schema_version: "1"` | Visualization |
| LaclauGPT (meta) | `docs/examples/ai26-ideologies.example.yaml` | synthetic sampling-profile example | n/a (example) | meta |

### Conflicts found, and how they are resolved

1. **Three "AI26 codebooks" with three version schemes.** Collection's is a *collection* artifact
   (sampling taxonomy, no analytical labels); Analysis's `ai26-public-v2` is a *coding* artifact;
   Visualization's file is a binding, not a codebook. Resolution: they are not merged. Each keeps
   its owner and version, and the study identity `ai26` plus this table is what makes them one
   programme. Merging them would put analytical labels into the collection path, which
   `configs/studies/ai26.collection-codebook.yaml` forbids in its own `collection_boundary`.
2. **FI27 is still a study in configuration while the decision says it is a stream.** Resolved in
   the two codebooks: `ai26` gains `sampling_streams: [fi27]` and `legacy_project_aliases: [fi27]`;
   `fi27` gains `status: legacy_sampling_stream` and `superseded_by: ai26`. The FI27 file stays in
   place because its terms are still used and its history must remain readable.
3. **Visualization already points at the Analysis codebook by path.** That pointer is now the
   documented binding (`canonical_analysis_codebook`), not a duplicate.

## 3. Arenas: global scope, Finnish priority

All three arenas are global. Finnish material is prioritised inside each, most strongly in
parliamentary and grassroots work. Priority is a *collection* ordering, not an analytical weight:
it says where the next euro of collection effort goes.

| Arena | Scope | Finnish priority | Why |
|---|---|---|---|
| Elites | global | high, with active Finnish discovery | the identified elite is US-heavy by initial frame, not by claim |
| Grassroots | global | high | Finnish mobilisation (data centres, labour, creative work) is under-collected |
| Parliamentary / electoral | global | **primary** | Eduskunta and party material is the deepest existing Finnish stratum |

Geography and language are recorded separately and neither is inferred from arena or platform.

**Issue #673:** the Collection codebook v5 and example configuration now share `ai26-arenas-v1`; see [AI26 arena definitions](AI26_ARENA_DEFINITIONS.md). Official groups are contextual sampling sources, not automatically elite actors. Unknown roles and ordinary participants require downstream privacy review. This extends the #666 sampling plan without changing live reachability or historical records.

### Coverage assessment at 2026-12-08

Derived from the configured source families and the frame audit already documented in
`docs/AI26_ARENA_AND_SOURCE_COVERAGE.md` and `docs/AI26_CORPUS_DENOMINATORS.md`; **not** a fresh
count, and not a claim about the world.

| Arena | Global | Finland |
|---|---|---|
| Elites | configured (RSS, X, web) | **thin and concentrated** — the 30 Nov frame audit put ETLA at 41 of 42 Finnish-language elite records |
| Grassroots | partial — commentary and campaign coverage, few movement sources | **gap** — little Finnish grassroots mobilisation sourcing |
| Parliamentary | gap — no international parliamentary collectors | **strongest** — Eduskunta cycle, party programmes, fi/sv material |

Two of these cells are the reason the issue exists: the Finnish elite cell is too concentrated to
generalise from, and the Finnish grassroots cell is close to empty.

The parliamentary cell changed on 2026-12-08 with the sibling merge: Instagram and TikTok are now
enabled for AI26 with a merged parliamentary roster (President, Government, Parliament, one row per
registered party), so the Finnish parliamentary stratum now spans X, Instagram and TikTok rather
than X alone. That is a new stratum, not a relabelled old one, and its yield is not yet measured in
this document.


## 4. Source-discovery plan (Finnish priority within global arenas)

Ordered, bounded, and source-by-source — no bulk import, no guessed handles.

1. **Parliamentary (primary).** Continue the Eduskunta cycle; add committee and policy-document
   coverage; register party programmes per party with a recorded selection rationale; keep Swedish
   material (Riksdag is *not* Finnish evidence and must not be filed as such).
2. **Grassroots.** Register Finnish movements and campaigns around data centres, energy, labour,
   creative rights, surveillance and democratic control — including pro-AI and ambivalent
   formations, not only opposition. Discovery terms come from the codebook, not from a news article
   about one protest.
3. **Elites.** Actively diversify away from the single dominant institution: add Finnish firms,
   research organisations, civil-society voices and public intellectuals across political and
   technological positions. Affiliation is recorded as provenance, never as ideology.
4. **Global.** Keep the existing global feeds and accounts; add selected international politicians
   who actively address AI (e.g. Sanders), European institutions and other national parliaments,
   each verified before registration.

Every registration follows the existing rules: verified homepage and feed, arena, source family,
reason, audit line, and no duplicate identity.

## 5. Cutover: source by source, reversible

**Already executed on 2026-12-08 by the sibling merge run** (`docs/FI27_MERGED_INTO_AI26.md`,
still uncommitted in the shared checkout at the time of writing): 703 FI27 records copied into
`ai26__records` with a `merge` block naming the source document, 25 skipped because the
`source_url` already existed, `fi27__records` left untouched at 728; the two FI27 capture units and
both FI27 timers stopped and disabled; 12 FI27 feed rows added to the Laskin manifest with
`legacy_study: fi27`. That work is the record and host half of the cutover and is not duplicated
here.

What this change adds is the part that merge explicitly left open — *"one canonical codebook across
Collection, Analysis and Visualization is a cross-repository change and was not attempted here"* —
and the rules below, which the codebook now states rather than leaves to memory:

1. A former FI27 source enters AI26 through the **same canonical collection path** as any AI26
   source (same builders, same `source_url` identity, same relevance workflow).
2. Deduplication is by canonical `source_url`. A source already collected under `fi27__records`
   is not collected twice; if the same URL appears in both, the AI26 record is new provenance,
   not a copy of the row.
3. Historical FI27 records keep `project_id: fi27` and their identifiers. There is no bulk
   relabelling, no rewriting of `project_id`, no deletion.
4. The stream tag travels with new collection (`sampling_stream: fi27`), so "Finnish political
   communication" remains queryable without pretending the older rows were always AI26.
5. Reversal is possible at any step: the stream declaration is configuration; removing it stops
   new Finnish-stream collection without touching stored records, and re-enabling the FI27 units
   restores the previous collector path.


## 6. What stays unchanged

- **Text-only.** No media download, no Allas upload activation; existing transcripts and text
  metadata remain valid.
- **EP24 isolation.** Untouched, and not a project name this pipeline can carry.
- **TOMI-LOCKED definitions** and human-owned codings are not edited by this change.
- **MongoDB/Redis contracts.** The same canonical record and handoff shapes.
- **Scheduled jobs.** No new job is added by this change; the single `noopunk-daily-collection` run remains; the former FI27 health cron was reported retired in #666.

## 7. Open items this document does not close

- **Live coverage numbers** after the cutover are not measured here; the table above is a
  configuration assessment.
- **Analysis and Visualization** consume `project_id` and their own codebooks. Aligning their
  study identity to "AI26 with streams" is a sibling-repository change
  (Analysis #749, Visualization #424), not this PR.
- **Human submission path** for field reports (issue #629 item 5) is still unbuilt.
- The **ETLA concentration** is documented, not fixed: fixing it requires new Finnish sources,
  which is collection work with human review of the selection rationale.

## 8. Daily measurement and remaining acceptance

The existing `tools/collection_health.py --json` reports AI26 as the active corpus
and checks retired FI27 services for unexpected activation. Its additional read-only
MongoDB aggregates show global and Finnish counts and capture yield in the past
24 hours, across the three scalar arena routes plus unattributed. Global includes
Finland; no country is inferred from language. The output also includes source-type
and language breakdowns, stored duplicate URL counts and the checked-out
codebook/arena-contract versions. This is coverage, not a measure of relevance or
ideological strength. It does not measure overlap, distinct source-family reach,
duplicate collection attempts, access failures or the deployed revision; these
must be drawn from verified private source/run ledgers or marked unverified.

Use the same daily field report to record these measures, source-selection rationale,
missing cells, access limitations, and private provenance. For each prioritized
stratum, review actual yield and then register one verified source at a time through
the existing authorized collector. Finnish parliamentary coverage should compare
party and institution coverage against an independently documented roster; Finnish
grassroots work should discover public mobilization and official group statements
without identifying ordinary participants; Finnish elite work should diversify
institutional origin and communicative context. Report denominators where known
and distinguish discovery candidates from verified collection and analysis-ready records.

**Acceptance still pending:** live source-by-source cutover verification (including
the previously reported duplicate feed declarations), source expansion and measured
post-cutover yields; sibling Analysis/Visualization codebook and privacy acceptance;
and private runtime revision checks. Do not claim that a checked-in example,
successful unit test or historical report establishes these live conditions.

## 9. References

- `LaclauGPT_Ideological_Contestation_Over_AI.md` §4.1–4.4 (arenas, validation, limitations,
  ethics) — read before this change.
- `docs/AI26_ARENA_AND_SOURCE_COVERAGE.md`, `docs/AI26_CORPUS_DENOMINATORS.md` — existing measured
  coverage records.
- `configs/studies/ai26.collection-codebook.yaml` v5 — the machine-readable version of §3.
- Issue #614 (consolidation decision), PR #663 (Finnish party feeds and reversible cutover).
