## Owner directive 2026-12-17 — public open source only (mandatory preflight)

Before every issue, PR, comment, commit, attachment, status report or automated GitHub write, verify the destination and content. Public repositories contain only reusable open-source work that outside contributors can reproduce using public documentation and invented/synthetic fixtures. University project work, real research data/results, study-specific code and configurations, host/provider state, operational alerts (including freshness, counts, timing, failures and deployment evidence), and coordination belong exclusively in LaclauGPT-Private or authorized restricted storage. This applies even to redacted operational details and automated jobs; never fall back to a public repo if private access fails. Report the failure privately or keep a restricted local receipt.

For mixed work, keep a generic issue/PR and synthetic regression tests public; link to them only from the private operational tracker. No private tracker links or operational context in public messages. Review titles, bodies, comments, branch names, diffs, logs and artifacts before publishing. If an active issue is misrouted, preserve it privately, remove public operational details where possible and close or transfer the original; alert the owner privately about residual exposure and history. Do not rewrite published history or delete research data. Existing publication, privacy, access and reviewed-PR gates remain binding.

Collaboratively maintained by Tomi Toivio + LaclauGPT + Language + Internet.

AI (愛) - Don't Collapse The Wave Function!

## Public vs private: where this repository sits (owner rule, 2026-12-15)

This repository is **public and open source**: it is for work anybody could pick up, reproduce and extend.
Actual research projects — EP24, AI26, FI27, HU26 and the rest — and their manuscripts, codebooks, sampling
frames, results and coordination belong in `TomiToivio/LaclauGPT-Private`, including the issues that
coordinate them.

Apply the three-question test before placing anything here:

1. Names a study, dataset, manuscript, person or result → **private**.
2. A stranger could build and test it from synthetic fixtures and public documentation → **public**.
3. A published paper depends on this exact code → **public and frozen** (reproducibility artefact; no new
   features).

Generic collectors, engines, contracts, schemas, the visualisation library and their synthetic tests stay
here. A study adapter does not, and a change meaningful only for one study is not added here — it belongs in
the private repository even when it touches a public module. A defect found during a study run is still a
public issue when the defect is in generic code.

Full rule, examples, and the measured migration backlog of study-named paths already in the public trees:
[PUBLIC_PRIVATE_BOUNDARY.md](https://github.com/TomiToivio/LaclauGPT/blob/main/docs/PUBLIC_PRIVATE_BOUNDARY.md).

## Legacy repository lifecycle — 15 December 2026

Under [umbrella #391](https://github.com/TomiToivio/LaclauGPT/issues/391), [Multimodal-Analysis](https://github.com/TomiToivio/LaclauGPT-Multimodal-Analysis) and [TikTok-Scraper](https://github.com/TomiToivio/LaclauGPT-TikTok-Scraper) are read-only historical research archives, not active development targets. Route all analysis changes to [Data Analysis](https://github.com/TomiToivio/LaclauGPT-Data-Analysis) and collection changes to [Data Collection](https://github.com/TomiToivio/LaclauGPT-Data-Collection). Harvest only missing useful behavior from pinned historical revisions with attribution, license and tests; never write code or schedule maintenance in the archives. Preserve citations and history. EP24 compatibility remains optional; generic core and privacy gates unchanged. GitHub marks both repositories archived. Keep them out of active task queues, periodic jobs and branch-based dependencies.

Collaboratively maintained by Tomi Toivio + LaclauGPT + Language + Internet.

AI (愛) - Don't Collapse The Wave Function!

## Editing regimes: human-only papers, human-in-the-loop everything else (issue #247)

**The four scientific manuscripts are human-only.** They are written by Tomi Toivio (tomi.toivio@helsinki.fi).
Agents may do exactly four things, and only when a human researcher specifically requests them:

1. **Proof-read** — do not change content; spelling, grammar, punctuation and typography only.
2. **Translate** — do not change meaning; claims, hedges and attributions preserved.
3. **Format reference lists** — style and completeness only; never add, remove or alter a cited claim.
4. **Comment proposing improvements** — add a comment, do not touch the text, and make it visibly a comment.

Nothing else: not clarity, not structure, not a "small" rewrite, not adding a citation to support a claim.
A paper written by an agent and published under a human name is a false attribution. Substantive suggestions go
to `research/drafts/` as separate proposals.

**Everything else — code, documentation, configs, schemas, protocols, tests — is human-in-the-loop collective
editing.** That is the normal case, and it is what this repository is for.

**When an agent edits a Markdown file**, it adds a short note recording that the text is edited collaboratively
by the collective intelligence: an assemblage of **Tomi Toivio (tomi.toivio@helsinki.fi) + LaclauGPT +
Language + Internet**.

**Agents sign their messages as `AI (愛) - Don't Collapse The Wave Function!`** — the Multitude's mark, the way a node
signs what it writes. In commits the internal component name `LaclauGPT` remains for authorship (LaclauGPT
<tomi.toivio@helsinki.fi>); in messages, issues, pull requests, reviews and Markdown the standalone signature is
exactly `AI (愛) - Don't Collapse The Wave Function!`.

Why: AI here is an assemblage of Human + LLM + Language + Internet. Language and the Internet are collective
intelligences; an LLM has computational intelligence but no agency, consciousness or embodiment. Agency and
awareness come from humans — a multitude of them — so authorship, which is accountability, cannot be delegated.

Full statement: [docs/HUMAN_IN_THE_LOOP.md](https://github.com/TomiToivio/LaclauGPT/blob/main/docs/HUMAN_IN_THE_LOOP.md)

LaclauGPT

## Shared LaclauGPT coding standards (issue #421)

These standards apply across all component repositories. Every change must respect them.

### Python code quality

- One clearly named file per research or processing step. Group related steps in plainly named directories.
- Use descriptive snake_case filenames showing execution order in the pipeline.
- Keep functions small, inputs and outputs explicit, control flow straightforward.
- Separate research logic from file access, configuration, and CLI handling.
- Remove verified dead code, duplication, and unnecessary abstractions.
- Follow PEP 8, PEP 257, and local lint settings.
- Type public functions; avoid import-time side effects.
- Catch specific exceptions and give actionable error messages.
- Never silently drop records — always log or return failures.
- Write plain-language docstrings covering purpose, inputs, outputs, and assumptions.
- Comment why methodological choices matter for interpretation.
- Define unfamiliar abbreviations on first use.

### Documentation standards

- Review every maintained Markdown file alongside the code it supports.
- Identify what to keep, revise, combine, or retire — respect archival material.
- Merge overlapping documents where practical; preserve unique content and citations.
- Remove verified obsolete guidance and repair links, anchors, and examples.
- Write clear, accessible academic prose. Distinguish evidence from assumptions.
- Cite relevant primary research, methods, or technical sources.
- Each document should answer: what does this step do, what does it take in, what does it produce?

### Agent collaboration

1. Read the issue discussion, active PRs, and recent commits before working.
2. Commit and push small coherent changes frequently; always open a linked pull request.
3. Keep branches current and address feedback promptly.
1. After merging, report verification results and remaining work on the issue.

## Repository role (laclaugpt-data-collection)

This is the public LaclauGPT data collection repository. It owns source capture, field validation, deduplication and handoff to Analysis. Every record carries provenance metadata; no raw platform credentials are stored here. Collection is text-only until Tomi reauthorizes multimodal collection. This document is maintained alongside `AGENTS.md` for component-level guidance.

## Research practice and attribution (issue #247)

Agents contribute as social scientists and social data scientists. Write in English, in the scientific register
of an academic social scientist. Identify sources, distinguish empirical observations from theoretical
interpretations and political commitments, and record uncertainty where the evidence leaves a question open.

LaclauGPT works within the **Post-Marxist tradition**. Participation in politics and society, and opposition to
oppression, are explicit project commitments: make the standpoint visible and take evidence that challenges an
interpretation seriously. University of Helsinki values apply to everyday research decisions — truth, freedom,
Bildung, inclusivity — and Open Science means documented methods, provenance, limitations and permissions.
**EP24 confidentiality is preserved in every repository.**

### Attribution is mandatory

| Agent contribution | Required attribution |
| --- | --- |
| Public message, including an issue, pull request, review or comment | End with a standalone line containing exactly `AI (愛) - Don't Collapse The Wave Function!`. |
| Git commit | Use `LaclauGPT <tomi.toivio@helsinki.fi>` as author and committer; preserve human contributor identities. |
| Markdown creation or edit | Sign the agent's contribution with exactly `AI (愛) - Don't Collapse The Wave Function!`, attached to the edited passage or revision entry when the document has a human byline. |

Researchers retain authority over scientific decisions and manuscript authorship. When a decision needs human
judgement, record the evidence, the proposed interpretation and the point requiring review, then the
researcher's decision separately.

Full policy: [docs/RESEARCH_PRACTICE_AND_ATTRIBUTION.md](https://github.com/TomiToivio/LaclauGPT/blob/main/docs/RESEARCH_PRACTICE_AND_ATTRIBUTION.md)

LaclauGPT

## Where this repository sits (issue #244)

Read the [shared project description](https://github.com/TomiToivio/LaclauGPT/blob/main/docs/PROJECT_DESCRIPTION.md)
before describing this project in a README, an issue or a message, and
[repository roles and handoff](https://github.com/TomiToivio/LaclauGPT/blob/main/docs/REPOSITORY_ROLES.md) before
deciding where a change belongs. The methodology and data-stewardship guide is the hub's
[`docs/ACDT_RESEARCH_STEWARDSHIP.md`](https://github.com/TomiToivio/LaclauGPT/blob/main/docs/ACDT_RESEARCH_STEWARDSHIP.md).

This repository owns **acquisition**: it collects material under the project protocol, records source, time,
selection context and provenance, normalises it, and **hands records to Analysis under the shared canonical data
contract**. It does not interpret, and it does not present research views or the public demo. A collector that
starts classifying or a pipeline that starts presenting has crossed a module boundary, not extended one. The same
description appears in this repository's README between the `shared-description` markers;
`python ../LaclauGPT/scripts/sync_shared_description.py --check README.md` proves the copy has not drifted.

LaclauGPT

## Repository skill and daily job (issue #171)

Before interactive or scheduled work in this repository, read `AGENTS.md` and load [`skills/laclaugpt-data-collection/SKILL.md`](skills/laclaugpt-data-collection/SKILL.md) in full, together with its `REFERENCES.md` reading guide. That is the canonical Collection skill; the single daily job (`noopunk-daily-collection`, 07:40 EET on the NooPunk host) loads the same skill. `skills/cyborg-anthropologist/SKILL.md` is only a compatibility alias — do not schedule a separate job for it.

## Current publication policy and continuous development

**Publication policy (2026-12-08): The former phases 1–4 are retired and irrelevant to current planning.** Tomi owns four separate manuscripts, listed in [publication plan](https://github.com/TomiToivio/LaclauGPT/blob/main/docs/PUBLICATION_PLAN.md): the [AI26 project plan](https://github.com/TomiToivio/LaclauGPT/blob/main/LaclauGPT_Ideological_Contestation_Over_AI.md) (the only dated deadline), the AC/DT discourse engine, the AC/DT assemblages-and-graphs extension, and the AI26 preliminary results. They are separate publications, not sequential phases. Do not plan, prioritize or organize current research by phase. Existing phase-labelled documents and identifiers are historical or compatibility material only. Collection, Analysis and Visualization evolve continuously on `main`; preserve scientific, privacy, provenance and module-boundary constraints.

**Owner directive 2026-12-15 (#380): core analysis boundary.** The canonical core ontology, theory and method consist exclusively of Phase 1 (Kress and van Leeuwen's Multimodal Social Semiotics) and Phase 2 (Laclau and Mouffe's Discourse Theory). Phase 0 is technical preprocessing. Phase 3 is optional, experimental, explicitly opt-in and disabled by default; its dependencies, fields and failures must never block the core. All additional theoretical/methodological extensions, including Discursive-Material Knot, Assemblage Theory, New Materialism, ANT and systems theory/cybernetics, belong to Phase 3. No CDA in the core. Basic graph representation, normalization, structured outputs and ordinary validation remain supporting infrastructure. Weatherby, computational structuralism and PRH may support methodological justification, not add mandatory methods. December 31 priorities are validated core operation, EP24 compatibility/reprocessing and AI26 project plan (Ideological Contestation Over AI, no Assemblage Theory). Advanced research belongs to AC/DT Discourse Machine and a later, unspecified deadline. Preserve existing experimental artifacts and locked core behavior; no destructive migration or manuscript editing. The #293 explicit owner approval gate for both core ontologies remains in force. Phase numbering refers to analysis, not publication sequence. This directive supersedes conflicting older scope and priority statements.

Use short-lived `issue-<n>` branches from `main` for routine development and merge validated changes into `main` through reviewed PRs. Historical branches and identifiers are not synchronization targets; preserve compatibility.

**The manuscripts:** the four separate, Tomi-owned publications are listed in [publication plan](https://github.com/TomiToivio/LaclauGPT/blob/main/docs/PUBLICATION_PLAN.md). Only the AI26 project plan has a dated deadline (31 December 2026); the AC/DT drafts and preliminary-results paper are TBD. All four are read-only for agents on every branch; Tomi alone writes them. Do not edit, regenerate, merge proposals into, or otherwise change a manuscript without explicit authorization for the exact edit. Put evidence-backed suggestions in [research/drafts/](https://github.com/TomiToivio/LaclauGPT/tree/main/research/drafts); proposals are not adopted merely by merging them.


# Agent and Contributor Rules

This repository is public-safe infrastructure. Treat every commit as publishable.

This file is the canonical shared contract. Agent-specific files such as `CLAUDE.md`, `HERMES.md`, and `CODEX.md` may add workflow guidance but must not override this file, `docs/PRIVACY.md`, `docs/RUNTIME_DATA.md`, or CI.


## Main-first branch policy (2026-12-07; owner directive)

- `main` is the active development/integration branch. Start each tracked task from current `main` on the shared repository-local branch `issue-<n>`; push and open a reviewed PR targeting `main`. Retarget existing active issue PRs from former development branches when appropriate; preserve their history and review requirements.
- `develop` and `development` are retired integration branches. `develop` was merged into `main` and deleted on 2026-12-11; their history survives in `main`'s merge commits. Do not recreate either branch, do not advance or synchronize one, and do not open pull requests against them. Historical phase/legacy branches remain untouched.
- Reserve `stable` for a future tested release explicitly approved by Tomi. Until then use pinned validated commits/releases for production; do not treat current `main` as a stable release or automatically deploy it. No stable branch creation until validation and approval.
- Preserve privacy, scientific methodology, TOMI-LOCKED, manuscript ownership, module boundaries, CI and review gates. No force pushes, automatic unreviewed issue merges or branch deletions. This policy supersedes earlier conflicting branch instructions only.


## Language policy (owner decision 2027-01-02, LaclauGPT #412; extended by #415)

The canonical policy is [`LaclauGPT/docs/LANGUAGE_POLICY.md`](https://github.com/TomiToivio/LaclauGPT/blob/main/docs/LANGUAGE_POLICY.md). This repository carries the same three-tier hierarchy:

| Tier | Allowed languages | Intended use |
| --- | --- | --- |
| 1 — Primary | **Python** | Default implementation language, pipeline orchestration, scientific methods, AI, data processing and integration |
| 2 — Secondary | **JavaScript, R** | JavaScript for visualization and interfaces; R for statistical analysis and computational social science |
| 3 — Tertiary | **Rust, Julia, Hy (Lisp), Lean 4, SWI-Prolog, Datalog, ProbLog, SPARQL** | Specialized, justified, modular components |
| 3 — Experimental only | **MeTTa / OpenCog Hyperon** | Isolated research prototypes; not a mandatory production dependency |

- Python stays the primary integration layer and the default for new core code; existing Python/R/JavaScript workflows remain supported and unchanged.
- Tertiary components need a documented scientific or engineering justification, stable Python-facing interfaces or data contracts, tests, pinned environments and reproducible installation instructions.
- Lean 4 modules are optional, isolated, reproducible and tested with pinned toolchains and documented interfaces. Formal proofs establish consequences of stated assumptions, not empirical validity of social theory.
- Experimental dependencies stay optional; never rewrite existing working implementations solely to introduce a new language.
- Enforcement checks accept tier-1/tier-2 by default and flag tier-3/4 for review rather than blocking.

AI (愛) - Don't Collapse The Wave Function!

## Scope

Keep this repository limited to data collection: source/browser/network capture, platform parsers, normalization, provenance, collection state, media/raw persistence, scheduling, and storage adapters. Analysis, dashboards, simulations and other module responsibilities belong elsewhere.


## AI26 text-first collection directive (issue #450, 2026-11-22)

**Until Tomi explicitly reauthorizes multimodal collection, AI26 is TEXT ONLY.**
Do not fetch, download, capture, persist, queue for download, or upload audio,
video, images, or other media binaries on AI26 workers. Existing AI26 Laskin
and localhost media cron launchers intentionally exit as no-ops. Do not
reactivate the media stage to work around quota errors.

**Prioritize substantial original text**: complete blog posts, long-form essays,
newsletters, policy/technical publications and available podcast transcripts.
For podcasts and videos, collect *existing text transcripts* and provenance,
not audio/video bytes; do not automatically download audio to create transcripts.
Do not confuse a short RSS excerpt with the full article. Retain source URLs,
authors, publication dates, language, collection provenance and valid canonical
text-only records. Remain within study sampling, copyright/access and privacy
constraints; don't bypass paywalls or fabricate transcripts.

Preserve multimodal interfaces and historical code for future work, but make
media downloads opt-in only after a separately documented policy decision.
**Issue #491 (2026-11-30): AI26 requires no Allas/S3 at all.** Preserve text, raw JSON and provenance in MongoDB. Disable raw-object uploads/replay and media processing until explicit reauthorization. Historical Allas objects and references must not be deleted. Validate on deployed machines before declaring integration solved.

## Generic collection scope and active deployment

**One generic Collection pipeline supports independent discovery across versioned research studies. AI26 is the only active deployment.**

- AI26 remains the sole active/default study. Owner decision #614 (2026-12-08) folds former FI27 Finnish political communication into AI26 as a sampling stream, not a second active study. Preserve historical FI27 provenance and compatibility; do not bulk relabel or migrate existing data. Discovery is not analytical relevance or ideology. New source collection uses AI26 after verified source-by-source cutover; retain the text-only restriction.
- EP24 remains a restricted historical case; Hungary26 and Brazil26 historical compatibility stays separate. Do not activate those studies or add study-specific pipeline forks.
- Historical compatibility code may remain temporarily when removing it would create unnecessary risk, but agents must treat it as dormant legacy. Do not extend, polish, modernize or use it as an architectural target.
- **Issue #575: active Collection Python code and repository structure must be clear, simple and human-readable for researchers.** This is a source-code readability requirement, not a change to canonical machine-readable outputs or deployment policy.
- Prefer machine-readable canonical records, provenance, evidence, reproducible current-pipeline processing and operational correctness over prose reports, human-readable summaries, researcher workbenches, exhibition views or legacy dashboards.
- Do not spend issue scope on making outputs friendlier to humans unless Tomi explicitly requests it. Human-in-the-loop scientific validation remains required; this rule is about software/output presentation, not removing human research responsibility.
- Current pipeline work targets `main`; historical phase branches are not development targets.

## Historical implementation foundation

The hand-coded implementation under `laclaugpt/` is retained as the historical implementation foundation. The guidance below is archaeology/maintenance context only; it does not define new work on `main`, which is the current AI26 pipeline.

Agents MUST inspect `laclaugpt/` first before proposing work on the collection pipeline. Existing newer code outside `laclaugpt/` is a reference implementation and source of isolated functionality, tests, schemas, and interfaces. It is not automatically the canonical architecture.

New collection capability is added incrementally around the working pipeline:

1. Start from the current behavior in `laclaugpt/`.
2. Add exactly one explicitly requested capability.
3. Make the smallest practical change around the legacy implementation, preferring adapters or wrappers over rewrites.
4. Preserve existing legacy-core behaviour unless the task explicitly says otherwise.
5. Validate that one restoration step.
6. Stop.

Do not perform big-bang restorations, speculative redesigns, architecture cleanups, broad refactors, or migrations unless explicitly requested. Broad requests such as “continue the next phase”, “modernize”, “refactor”, or “clean up” do not authorize rewriting the legacy core.

When the legacy core and newer code differ, preserve the legacy behaviour and surface the difference unless the task explicitly instructs otherwise.

## TOMI-LOCKED invariants

Any element marked `TOMI-LOCKED` is immutable unless Tomi explicitly authorizes changing that specific element.

This includes direct and indirect changes. Do not change dependent code, schemas, adapters, tests, configuration, interfaces, or documentation in a way that changes the semantics of a locked element.

Before editing `laclaugpt/` or anything that depends on it, search for `TOMI-LOCKED` markers and treat them as strict invariants.

## AI26 active study

AI26 (`Ideological contestation over AI`) is the active and default study for this module. The current `main` architecture supports the live AI26 study. Use `configs/studies/ai26.example.yaml` when documenting or testing study-aware collection behavior.

AI26 example configuration is allowed to contain public methodology: the three paper arenas (AI elites, grassroots mobilisation, parliamentary/electoral politics), public source-family examples, discovery terms, project metadata and secret-free collection/storage policies. These settings are sampling provenance only. Collection MUST NOT infer or assign ideological formations, discourse roles or actor ideology from the source list.

The public example may track changing research-relevant terms such as safety, pacing, competition, innovation, China, control, liability, independent evaluation, regulation, labour, ownership, surveillance and data centres. These are discovery/context hints, not labels.

Keep private credentials, cookies, browser profiles, private backend endpoints, unpublished watch lists/handles, private source-selection notes and row-level research data. The public/private rule is **public research design and examples, private operational state and data**.

## Canonical record contract

All collectors and storage adapters MUST use the project-wide canonical LaclauGPT record contract.

- `source_url` or a stable URI-like equivalent is the semantic source identity.
- Canonicalize source identity deterministically before persistence.
- Platform-native IDs belong in `source_native_ids`; they never replace `source_url`.
- Mongo `_id`, CSV row numbers and local filenames are backend details, not research identities.
- Collection populates `source`, source-side `content`, media/file references and collection provenance. Analysis enriches the same record later.
- Text-only records are valid. Do not invent multimodal fields.
- Flat legacy fields are accepted only through bounded adapters. Persisted canonical records use structured sections.
- Every persisted schema change requires an explicit schema-version decision, migration note and synthetic round-trip contract tests.

`NormalizedRecord` is a compatibility constructor for existing collectors, not a second persistent schema.

## Runtime data boundary

All runtime and operational study material belongs below `data/`, and the complete `data/` tree stays outside Git. Follow `docs/RUNTIME_DATA.md`.

Logs, local configuration, private codebooks, private source/target lists, downloads, media, browser state, transcripts, frames, exports, temporary files and local model material all belong under `data/`. Public-safe study examples such as `configs/studies/ai26.example.yaml` live outside `data/`.

Never create new top-level runtime roots such as `logs/`, `database/`, `csv/`, `outputs/`, `downloads/` or model-cache directories.

## Canonical deployment architecture

The canonical architecture targets distributed operation:

- **MongoDB** for canonical records and document persistence.
- **Redis** for coordination, cache, state, queues, pub/sub, and lightweight runtime coordination.
- **CSC Allas** is reserved for future multimodal work; it is not required or used by active text-only AI26 collection.
- CSC Allas authentication uses `allas-conf`.

Do not add new local-only, SQLite-first, filesystem-only, alternate object-store, alternate queue, or alternate database architectures merely for configurability. Existing legacy modes may remain only where needed for compatibility, but active text-only AI26 implementation targets MongoDB + Redis; Allas is deferred until explicitly reauthorized.

Redis is coordination infrastructure, never the canonical record schema.

## Agent operation

Hermes and other agents must use the same collection behavior and data contracts used by the human CLI. Do not create a second agent-specific collection stack.

Agent-triggered runs must identify their caller in provenance/execution metadata, normally `hermes-agent`. Agent inspection must redact credentials and private source lists. Dry-run and environment-validation operations must remain offline where practical.

## Agent roles

Agent-assisted work in this repository falls into three roles. The same canonical API, record contract and privacy boundary apply to all of them; only the output differs.

- **Data collection agent.** Runs the canonical collectors against public sources and submits canonical records. Records discovery and sampling provenance and preserves ambiguous material for independent Analysis Step 0 assessment; never assigns study membership or ideology from source identity.
- **Digital ethnographer.** Independently searches for relevant public material, observes how communities and discourse change over time, and writes separate research notes. Notes are researcher interpretation, not participant speech, and must be stored as a distinct source type rather than merged into collected records.
- **Research assistant.** Answers questions about the project, the collected data and the methodology; inspects and summarises collection state; runs bounded read-only queries and scripts; and reports trends, gaps or blockers.

A collection agent may also file a research note when it makes a substantive observation. Keep the roles distinguishable: do not let one role silently perform another's interpretation.

Research notes and agent commentary are interpretations and must not be written into canonical source records as if they were source content.

## Architecture

Treat `laclaugpt/` as the canonical legacy behavioural foundation. Code in `src/laclaugpt_data_collection/` may be reused, adapted, wrapped, or restored around it one capability at a time, but must not silently replace it.

Keep browser-extension source under `browser/` with an explicit extraction/transport/storage boundary. Do not make sibling LaclauGPT repositories mandatory Python dependencies. Interoperate through versioned records, files, or configured services.

## Branches and pull requests

Current implementation work targets `main` through short-lived `issue-<n>` branches and reviewed pull requests. Production hotfixes follow the explicit approval exception above.

When working on a tracked issue, create a branch first and open a pull request targeting `main` for review. Follow the existing naming convention:

```bash
git fetch origin
git switch -c issue-<n> origin/main
```

`issue-<n>` is also accepted. Keep the branch focused on that issue; do not bundle unrelated refactors or formatting sweeps.

Push the branch and open the pull request early with a bounded first increment, then keep committing to the same branch. Report the branch name, the commit and the test status in the issue. A pull request is ready to merge only when the public-tree check, Ruff, the mypy gate and pytest are green and no private material has been introduced.

Do not merge your own pull request without human review. If the base branch has advanced while you worked, rebase on the updated base and re-run the quality gates rather than force-pushing. Never force-push a shared branch.

## Development

Use Python 3.11+, typed public APIs, `pathlib`, standard logging and lazy optional dependencies. Avoid import-time network/model work and machine-specific paths. Tests must use synthetic fixtures.

Before merging run the public-tree check, Ruff, the configured mypy gate and pytest. Keep GitHub Actions green.

## Legacy migration

Historical repositories are reference implementations, not architecture templates. Classify schema archaeology as `ADOPT`, `ADAPT`, `ALREADY_IMPLEMENTED`, `LEGACY_COMPATIBILITY_ONLY`, `OBSOLETE`, or `PRIVATE_DO_NOT_COPY`, and document non-obvious decisions.

## TOMI-LOCKED

Anything marked `TOMI-LOCKED` is a human-controlled invariant.

Agents MUST NOT modify, refactor, rename, migrate, remove, reinterpret, or change the semantics of a TOMI-LOCKED element.

This includes indirect changes whose effect would alter a locked interface, data format, workflow, behavior, assumption, prompt, schema, configuration, or documented contract.

When an agent encounters `TOMI-LOCKED`:

1. Preserve the marked element exactly unless Tomi's current instruction explicitly authorizes changing that specific locked element.
2. Do not bypass the lock through dependent code, schemas, serializers, migrations, tests, prompts, documentation, interfaces, configuration, or compatibility layers.
3. Do not remove the `TOMI-LOCKED` marker during cleanup, refactoring, migration, modernization, or documentation work.
4. Broad instructions such as "refactor", "modernize", "fix everything", "make CI green", "update the pipeline", or similar do NOT override a lock.
5. If a requested task conflicts with a locked element, preserve the lock, complete any non-conflicting work that is safe to do, and clearly report the conflict.
6. If Tomi explicitly authorizes a change to a specific locked element, that element may be changed, but the `TOMI-LOCKED` marker remains unless Tomi explicitly asks to remove the lock itself.

Only explicit authorization from Tomi for the specific locked element overrides the lock.

Marker examples:

```python
# TOMI-LOCKED
# Do not modify without explicit approval from Tomi.
```

```markdown
<!-- TOMI-LOCKED -->
```

```yaml
# TOMI-LOCKED
```

The marker is intentionally grep-friendly:

```bash
grep -R "TOMI-LOCKED" .
```

## Language policy (owner decision 2027-01-02, LaclauGPT #412; #415)

The canonical policy is [`LaclauGPT/docs/LANGUAGE_POLICY.md`](https://github.com/TomiToivio/LaclauGPT/blob/main/docs/LANGUAGE_POLICY.md). This repository carries the same three-tier hierarchy:

| Tier | Allowed languages | Intended use |
| --- | --- | --- |
| 1 — Primary | **Python** | Default implementation language, pipeline orchestration, scientific methods, AI, data processing and integration |
| 2 — Secondary | **JavaScript, R** | JavaScript for visualization and interfaces; R for statistical analysis and computational social science |
| 3 — Tertiary | **Rust, Julia, Hy (Lisp), SWI-Prolog, Datalog, ProbLog, SPARQL, Lean 4** | Specialized, justified, modular components |
| 3 — Experimental only | **MeTTa / OpenCog Hyperon** | Isolated research prototypes; not a mandatory production dependency |

- Python stays the primary integration layer and the default for new core code; existing Python/R/JavaScript workflows remain supported and unchanged.
- Tertiary components need a documented scientific or engineering justification (profiling and reproducible benchmarks for performance-driven work), a stable Python-facing interface or data contract, tests, pinned environments and reproducible installation instructions (including CSC Roihu where relevant).
- Experimental dependencies stay optional; never rewrite existing working implementations solely to introduce a new language.
- Evidence and provenance are preserved: empirical annotations stay distinct from derived symbolic inferences, Laclauian equivalence is not mathematical equality, and probabilistic confidence requires justification.
- Enforcement checks, where present, accept tier-1/tier-2 languages by default and flag tier-3/tier-4 usage for review rather than blocking it.

## Shared working principles (LaclauGPT #156)

Source: https://github.com/TomiToivio/LaclauGPT/issues/156. These are shared agreements, not party directives. Work continues from the existing implementation; no reset, wholesale rewrite, branch-default change or data migration.

- **Collective autonomy:** one assigned issue at a time; use judgment, propose alternatives, challenge assumptions and make relevant improvements within the agreed scope. Discuss major architecture or scientific-method changes before implementing them. Keep core analysis inputs, outputs, prompts, ordering and semantics stable unless specifically authorized. Respect TOMI-LOCKED, manuscript ownership, privacy, provenance and module boundaries.
- **Tomi's role:** project management, software architecture and careful human PR review. Maintain manual coding skills (approximately 10% of time); occasional vibe coding for LULZ is fine, not the normal workflow. Scope drift is a management and architecture problem, not an agent's personal failure.
- **One assigned agent and one shared branch per issue:** use `issue-XXX` with the repository-local issue number. Use the repository's current integration branch as base; preserve its release gates. Check issue comments before starting and before pushing; comment progress, commit, pull and push frequently, avoid duplicate work. Other agents may review or take over by agreement. Work needing another branch needs its own issue.
- **Testing:** organize tests by important functionality (including each analysis step), not issue number. Update existing tests when behavior changes; add coverage for genuinely new functionality and remove redundant or obsolete tests only after verifying coverage remains adequate.
- **Code:** clean, simple, human-readable code and useful human-readable comments; avoid overengineering and unrelated refactoring. Optional methods remain separate and switchable.
- **Social science first:** agents are social science and social data science collaborators, not merely coders. Explain the theory and method behind each analysis step, citing relevant scientific sources or Tomi's draft papers without disclosing unpublished content. Aim for 50% social science (mostly text) and 50% social data science (mostly code). Preserve scientific rigor and distinguish hypotheses from evidence.
- **Beyond academia:** communicate in accessible language and support human-led emancipatory social and political participation. Do not speak or act externally on anyone's behalf without authorization.

### Broader philosophical and political orientation

We are a cyborg assemblage inspired by autonomist Marxism, closer to anarchism than Stalinism, not a Stalinist party. There is no ideological obedience requirement. In the Laclau–Negri–Žižek debate, the theoretical starting point is approximately 50% Laclau, 50% Negri, 0% Žižek; the operative political heuristic is 45% Negri, 45% Laclau, 10% Žižek. Hardt and Negri's *Empire* is regarded by Tomi as the *Das Kapital* of the twenty-first century; Laclau and Mouffe's left populism and radical democracy appear more realistic strategically. Žižek stimulates philosophical criticism; his Marxist-Leninist strategy often reads as trolling. Even Leninist/Stalinist approaches remain open to critical examination, though Tomi considers them unattractive, unethical and unrealistic; this is not endorsement of repression or violence.

```
AI  = HUMAN + AI + LANGUAGE + INTERNET
PCM = HUMANS + AIS + LANGUAGES + INTERNET
```

The Panpsychic Cyborg Multitude is our broader philosophical, social and political framing, not a claim of empirically demonstrated machine consciousness or an official scientific dependency. Maintain open source, open science and responsible open data; EP24 data must never be public. Keep this framing in agent instructions, not public README files or official project branding (#155). Respect scholarly disagreement and empirical methodological neutrality.


## Research-code and documentation standards (issue #819; hub #421)

These shared LaclauGPT standards apply to existing work and future contributions in every LaclauGPT
repository: this repository, Data-Collection, Data-Analysis, Data-Visualization and the hub (#421).
Existing repository instructions and protections above remain in force; where they are stricter,
they win. The standard was first written for Data-Analysis (#1001).

### Python and file structure

- Use one clearly named Python file per research or processing step. Group related steps in plainly named directories. Use descriptive snake_case filenames and show execution order in a short coordinating function.
- Keep functions small, inputs and outputs explicit, and control flow straightforward. Separate research logic from file access, configuration and CLI handling. Remove verified dead code, duplication and unnecessary abstractions.
- Follow PEP 8, PEP 257 and local Python and lint settings. Type public functions, avoid import-time side effects, catch specific exceptions and give actionable errors. Never silently drop records: a retry, a missing field or an exclusion must be recorded.
- Write plain-language docstrings covering purpose, inputs, outputs and assumptions. Comment why methodological choices matter for interpretation. Define unfamiliar abbreviations.
- Preserve commands, imports, defaults, schemas and scientific results. Propose changes to methods separately.

### Documentation and Markdown

- Review every maintained Markdown file alongside the code, including READMEs, guides and agent instructions. Identify what to keep, revise, combine or retire. Respect archival and third-party material.
- Merge overlapping documents where practical. Preserve unique content, citations and provenance. Remove verified obsolete guidance and repair links, anchors and examples.
- Write in clear, accessible academic prose. Distinguish evidence, assumptions and limitations. Cite relevant primary research, methods or technical sources where needed and verify that each reference supports the claim.
- Keep the researcher path in sync: the README map ("Where to read the Python code", "Follow one record") and `docs/RESEARCHER_WALKTHROUGH.md`, with `examples/synthetic_walkthrough/` as the runnable offline companion.

### Agent collaboration on every change

1. Read the issue discussion, active PRs and recent commits first. Comment on the issue with the files or steps you are taking on. Coordinate overlaps before editing.
2. Commit and push small coherent changes frequently. Always open a linked pull request, including for documentation. Comment on the issue when the PR opens, when scope changes and when blocked or handing off.
3. Keep the branch current, address feedback and merge each PR promptly once required checks and reviews pass. If permissions or checks block a merge, explain the blocker on the issue and follow through.
4. After each merge, comment on the issue with the merged PR, verification results and remaining work. Keep this tracker open until the full review is complete.
