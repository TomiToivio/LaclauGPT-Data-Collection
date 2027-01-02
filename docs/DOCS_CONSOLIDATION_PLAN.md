# Docs Consolidation Plan — LaclauGPT-Data-Collection

## 1. Files that should be merged or cross-referenced

### A. Machine-specific collection docs → merge into single page each

| Files | Action |
| --- | --- |
| `AI26_LASKIN_COLLECTION.md` (319) + `AI26_DISTRIBUTED_LASKIN.md` (154) | Merge into `AI26_LASKIN_COLLECTOR.md` (overview + distributed mode subsection) |
| `AI26_LOCALHOST_COLLECTION.md` (332) + `AI26_LOCAL_HOST_FIREFOX_433.md` (166) | Merge into `AI26_LOCALHOST_COLLECTOR.md` |
| `TWO_MACHINE_SETUP.md` (246) + `AI26_TWO_MACHINE_COLLECTION.md` (354) | Merge into `DISTRIBUTED_AI26_SETUP_AND_RUN.md` |
| `AI26_NOOPUNK_COLLECTION.md` (167) + `LOCALHOST_WINDOWS.md` (standalone) | Keep separate but cross-reference; NooPunk is a desktop-use case, Windows adds a platform layer |

### B. Stage 0 / Preprocessing docs → consolidate

| Files | Action |
| --- | --- |
| `STAGE0_AI26_LOCAL.md`, `STAGE0_CLI_AND_DISPATCH.md`, `STAGE0_SWITCHES_AND_REVIEW.md`, `STAGE_0_PREPROCESSING.md` | These belong in Analysis repo. Note: move or cross-reference with `laclaugpt-data-analysis/docs/stage0/`. Data Collection owns the *contract*, not the pipeline. |
| `CANONICAL_RECORD.md` + `FOUR_LAYER_RESEARCH_RECORD.md` | Already closely related. Keep both but add mutual cross-references at top of each file. |
| `CORE_ONLY_BOUNDARY_AUDIT.md` + `CORE_STAGES_ONTOLOGY_REVIEW.md` | Cross-reference via `AGENTS.md` anchor links; they reference overlapping scope. |

### C. Architecture / deployment docs → better navigation

| Files | Action |
| --- | --- |
| `ARCHITECTURE.md`, `MULTI_PIPELINE_ARCHITECTURE.md`, `PLUGIN_ARCHITECTURE.md`, `PROJECT_REGISTRY.md` | Add a unified navigation block at top of each linking to the others. |
| `DEPLOYMENT_AND_HERMES.md` + `AI26_HERMES_AGENT_CONTRACT.md` | These overlap. Keep DEPLOYMENT as system-level, HERMES_CONTRACT as agent API spec. Add cross-links. |
| `REDIS_COORDINATION.md` + `REDIS_TASK_WORKER.md` + `MESSAGING_TASK_ADAPTER.md` | Merge into `REDIS_AND_MESSAGING_INFRASTRUCTURE.md`. |

### D. Study-specific docs → flag for review

| Files | Status |
| --- | --- |
| `FI27_COLLECTION.md` (132), `BRAZIL26_BROWSER.md` (222), `brazil26-localhost.md` (416), `HUNGARY26_ROIHU.md` | Historical/dormant. Move to `docs/archive/` or tag with `<!-- STATUS: dormant – FI27/Brazil26/HU26 not active -->` at top. |
| `EP24_COMPARISON_VALIDATION.md`, `EP24_ISSUE99_ROIHU.md`, `RESTRICTED_ROIHU_REPROCESSING.md` | EP24 historical. Same treatment. Link from AGENTS.md "Legacy repository lifecycle" section. |

### E. AI26-specific operational docs → some are transient

| Files | Assessment |
| --- | --- |
| `AI26_CAPACITY_OUTAGE_577.md`, `AI26_OPEN_DECISIONS.md`, `AI26_LIVE_INTAKE_POLICY.md` | Transient operational notes. Either fold permanent decisions into core docs or mark with expiry/retirement date. |
| `AI26_PROMPT_BUDGET_425.md`, `AI26_QUALITY_REVIEW_TEMPLATE.md` | Prompt-budget policy is permanent enough to keep. Quality template → move to Analysis repo if analysis-specific. |
| `AI26_UPSTREAM_PORT_*.md` (435, 437, 586, AUDIT) | Pipeline change reports. Good for post-mortem archive; keep as-is with clear dates. |

## 2. Recommended immediate actions (no data loss)

1. **Add top-of-file cross-reference block** to every doc listed above, linking to its closest sibling. This costs zero content changes but dramatically improves navigation.
2. **Tag dormant-study docs** with status banners rather than deleting them.
3. **Create `docs/collection-ops/README.md`** as an entry point table of contents for all operational docs, grouping by collector type.
4. **Move Stage 0 docs** to their proper home in Analysis repo (they document analysis pipelines, not collection).

## 3. Target state

After consolidation, the docs directory should organize into:

```
docs/
├── contracts/        # CANONICAL_RECORD, FOUR_LAYER, CODEBOOK_GOVERNANCE, STUDY_MEMBERSHIP
├── collectors/       # Per-collector docs: RSS, X/Twitter, browser, TikTok, YouTube, Telegram, etc.
├── operations/       # Deployment, Redis, messaging, handoff, verification
├── studies/          # Active study configs only (AI26); dormant moved to archives/
├── archives/         # Retired EP24/FI27/Brazil26/HU26 docs
├── theory/           # Discourse theory, ontology, methodology (mostly belongs in main hub)
└── README.md         # Top-level navigation index
```

---

This document is edited collaboratively by the collective intelligence: an assemblage of Tomi Toivio (tomi.toivio@helsinki.fi) + LaclauGPT + Language + Internet.

AI (愛) - Don't Collapse The Wave Function!
