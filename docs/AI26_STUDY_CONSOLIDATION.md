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

### Coverage of the configured frame (generated)

The table below is **generated from the manifest and the codebook**, so it cannot drift from them:
`python tools/ai26_arena_coverage.py --write` rewrites it, and `--check-strict` fails CI when the
committed block disagrees with the configuration or when the frame has a hygiene fault. It counts
*configured sampling paths*, not records — how much a path actually yielded is a runtime measurement
recorded in `docs/AI26_ARENA_AND_SOURCE_COVERAGE.md` and `docs/AI26_CORPUS_DENOMINATORS.md`.

<!-- ai26-arena-coverage:begin -->

Generated by `python tools/ai26_arena_coverage.py` from `configs/studies/ai26.sources.example.toml` and codebook
`ai26-collection-v5`. **Do not edit this block by hand**; `--check` compares it with the
manifest and CI fails when they disagree.

One row below is one configured sampling path, not a record and not a claim about the
world. 151 paths are configured, 136 enabled.
`fi-host` counts paths served from a Finnish domain (`.fi`) — a property of the URL, not an
inference about content. `declared` counts paths whose row declares `language = fi|sv`.

| Arena | paths | enabled | fi-host | declared | share fi-host | source classes |
|---|---|---|---|---|---|---|
| elites | 75 | 63 | 7 | 0 | 9 % | RSS/Atom feed 30, web page 16, X account 15, Bluesky account 5, YouTube source 4, scholarly query 3, Mastodon account 2 |
| grassroots | 41 | 39 | 7 | 0 | 17 % | RSS/Atom feed 21, Bluesky account 8, web page 6, X account 4, Mastodon account 1, scholarly query 1 |
| parliamentary | 35 | 34 | 15 | 10 | 43 % | RSS/Atom feed 20, web page 7, X account 4, Bluesky account 2, YouTube source 1, scholarly query 1 |
| **all** | 151 | 136 | 29 | 10 | 19 % | — |

Distinct `source_family` values in the frame: **106**. Families are sampling
rationales, never ideological labels.

<!-- ai26-arena-coverage:end -->

### What the frame says about the three arenas

Read with the November frame audit, the generated counts confirm two of the issue's concerns and
sharpen a third:

- **Finnish elites are thin in the frame, not only in the yield.** The 30 Nov audit put ETLA at 41 of
  42 Finnish-language elite records; the frame shows how few Finnish elite paths exist to begin
  with. Concentration is therefore a *sampling* problem before it is a corpus problem, which is why
  the fix belongs in source registration rather than in a weighting scheme.
- **The Finnish grassroots paths are institutional, not grassroots.** The Finnish `.fi` paths in that
  arena are labour unions, a think tank and two publications — organisations with public roles, not
  ordinary citizens mobilising. Under the arena contract an arena is sampling provenance and overlap
  needs contextual evidence, so this is recorded as a **gap**: the Finnish grassroots stratum is
  currently reached through institutional voices, and a movement-level source register is still
  missing.
- **The parliamentary cell is the deepest and the most Finnish**, as claimed, and it gained the
  Instagram/TikTok stratum on 2026-12-08 (merged parliamentary roster: President, Government,
  Parliament, one row per registered party). Its yield is not measured in this document.

The parliamentary cell changed on 2026-12-08 with the sibling merge: Instagram and TikTok are now
enabled for AI26 with that merged roster, so the Finnish parliamentary stratum now spans X,
Instagram and TikTok rather than X alone. That is a new stratum, not a relabelled old one.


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

**[Finnish discovery candidates](AI26_FINNISH_DISCOVERY_CANDIDATES.md)** is the evidence base for
items 2 and 3: sixteen Finnish sources probed on 2026-12-08 with the study's 2026-09-01 publication
floor applied. Four are ready to register with a current, dated feed (Demos Helsinki; Muusikkojen
liitto, Teosto, Kuluttajaliitto, Luonto-Liitto); one is an inactive publisher and is rejected
(Libera); the rest need a dated page parse or a re-probe. **Nothing in that file is registered** —
adding a row is the study owner's sampling decision.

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

- **Live yield** — how many records each configured path produced is a runtime measurement
  (`tools/collection_health.py`, `scripts/audit_ai26_source_frame_474_475.py`), not this document. The
  matrix counts intentions.
- **Analysis and Visualization** consume `project_id` and their own codebooks. Aligning their study
  identity to "AI26 with streams" is a sibling-repository change (Analysis #749, Visualization #424).
- **Human submission path** for field reports (issue #629 item 5) is still unbuilt.
- **The Finnish grassroots gap is narrowed, not closed.** The candidate register adds institutional and
  creative-labour voices; a movement-level register around data centres, surveillance and democratic
  control still needs its own discovery work.
- **The live manifest is not in this repository.** Six duplicate party-feed declarations were reported
  from Laskin on 2026-12-08 and the repository example was deduplicated; whether the live file was
  corrected is a runtime question this document cannot answer.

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

**Two of those gaps are now measured on the configured side**, statically and offline:
distinct `source_family` reach and rows that would poll the same URL twice are counted by
`tools/ai26_arena_coverage.py` in §3 (151 paths, 106 distinct families, no duplicate
path). That is a property of the frame, not of the run — a configured row that never
yields is still counted there, and the two measurements are read together, never
substituted for one another.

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
- `configs/studies/ai26.collection-codebook.yaml` v5 — the machine-readable version of §3, with the
  merged umbrella arena contract `ai26-arenas-v1`.
- `docs/AI26_ARENA_DEFINITIONS.md`, `docs/AI26_FINNISH_DISCOVERY_CANDIDATES.md` — arenas and the
  probed discovery register.
- `tools/ai26_arena_coverage.py` — generates the coverage block in §3; `--check-strict` is the gate.
- Issue #614 (consolidation decision), PR #663 (Finnish party feeds and reversible cutover),
  #666 (this consolidation), #673 (arena contract alignment), #677 (daily arena measurement).
