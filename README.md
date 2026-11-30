# LaclauGPT Data Collection

**Publication policy (2026-11-30): The former phases 1–4 are retired and irrelevant to current planning.** Tomi will write a new manuscript soon, potentially combining theory, methodology and preliminary results formerly assigned to phases 1–3. Do not plan, prioritize or organize current research by phase. Existing phase-labelled documents and identifiers are historical or compatibility material only. Collection, Analysis and Visualization evolve continuously on `main`; preserve scientific, privacy, provenance and module-boundary constraints.

**Tomi-owned manuscript:** [PAPER_DRAFT.md](https://github.com/TomiToivio/LaclauGPT/blob/main/PAPER_DRAFT.md) is read-only for agents on every branch. Tomi alone rewrites it. Do not edit, regenerate, merge proposals into, or otherwise change the manuscript without explicit authorization for the exact edit. Put evidence-backed suggestions in [research/drafts/](https://github.com/TomiToivio/LaclauGPT/tree/main/research/drafts); proposals are not adopted merely by merging them.


> [!IMPORTANT]
> **Continuous software development.** This repository's `main` branch maintains the current AI26 implementation. AI26 is the default and only project developed here. EP24, Hungary26 and Brazil26 are moving to separate project repositories. Historical compatibility code may remain, but it is dormant and must not drive new architecture or defaults. Human-readable/project-publication versions belong in the legacy EP24 or other project-specific repositories; this repository currently prioritizes machine-readable canonical data, reproducibility and live AI26 operations over human-readable reports or legacy dashboards.


[![CI](https://github.com/TomiToivio/LaclauGPT-Data-Collection/actions/workflows/ci.yml/badge.svg)](https://github.com/TomiToivio/LaclauGPT-Data-Collection/actions/workflows/ci.yml)

> **Part of the [LaclauGPT](https://github.com/TomiToivio/LaclauGPT) project.** The main LaclauGPT repository is the **meta-repository** and project front door: it contains the scientific paper, theory, shared architecture, canonical data contract and complete-system documentation. This repository is only the **Data Collection** implementation stage.
>
> **Project map:** [LaclauGPT / paper + meta-repo](https://github.com/TomiToivio/LaclauGPT) → **Data Collection (you are here)** → [Data Analysis](https://github.com/TomiToivio/LaclauGPT-Data-Analysis) → [Data Visualization](https://github.com/TomiToivio/LaclauGPT-Data-Visualization)

**LaclauGPT** is an open social-science research framework for **LLM-assisted computational discourse analysis** of large textual and multimodal corpora. It combines computational methods with interpretive political research while keeping model outputs traceable to source evidence, uncertainty, provenance and human review.

The current flagship research programme is **[LaclauGPT: Ideological contestation over AI](https://github.com/TomiToivio/LaclauGPT/blob/main/PAPER_DRAFT.md)**. The canonical theoretical and methodological contract is **[THEORY.md](https://github.com/TomiToivio/LaclauGPT/blob/main/THEORY.md)**.

The framework is developed around Ernesto Laclau and Chantal Mouffe's discourse theory and Emilia Palonen's work on populism, polarisation and hegemonic dynamics. The underlying architecture may be reusable, but this repository is currently focused on **operational AI26 work**. Other studies belong in separate repositories.

> [!WARNING]
> **Human-in-the-loop academic research only.** LaclauGPT's machine-generated summaries, classifications, discourse-theoretical codes, signifier roles, ideological formations, affects and other interpretations are preliminary analyses that must be verified by a human researcher. They are not ground truth or autonomous scholarly judgement. LaclauGPT is designed for academic research, not autonomous operational, administrative, intelligence, moderation, profiling or policy decisions about people or groups.


<!-- project-background:start -->
## Project background and funding

LaclauGPT grew out of research-software work at the **[Helsinki Hub on Emotions, Populism and Polarisation (HEPPsinki)](https://www.helsinki.fi/en/researchgroups/emotions-populism-and-polarisation), University of Helsinki**, and has been developed in connection with the **CO3**, **PLEDGE**, and **ENDURE** international research projects.

<!-- project-logos:start -->
<p align="center">
  <a href="https://www.co3socialcontract.eu/"><img src="https://raw.githubusercontent.com/TomiToivio/LaclauGPT/main/assets/co3-logo.svg" width="180" alt="CO3 project logo"></a>
  &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;
  <a href="https://www.pledgeproject.eu/"><img src="https://www.pledgeproject.eu/wp-content/uploads/2024/04/Pledge-Logo.png" height="88" alt="PLEDGE project logo"></a>
</p>
<p align="center">
  <small>CO3 and PLEDGE: European Union funding</small><br>
  <a href="https://european-union.europa.eu/principles-countries-history/symbols/european-flag_en"><img src="https://www.pledgeproject.eu/wp-content/uploads/2024/04/co-funded-by-european-union.png" height="54" alt="European Union funding acknowledgement for CO3 and PLEDGE"></a>
</p>
<p align="center">
  <a href="https://www.endure-project.org/"><img src="https://www.endure-project.org/_inhaltselemente/logo-kurz.png?width=500" height="54" alt="ENDURE project logo"></a>
  &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;
  <a href="https://www.aka.fi/"><img src="https://www.aka.fi/globalassets/aka_fi_vaaka_sininen.svg" height="44" alt="Research Council of Finland (Suomen Akatemia) logo"></a>
</p>
<p align="center"><small>ENDURE: University of Helsinki research funded by the Research Council of Finland</small></p>
<!-- project-logos:end -->

- **[CO3 — Continuous Construction of Resilient Social Contracts Through Societal Transformations](https://www.co3socialcontract.eu/)** studies how more democratic, inclusive and resilient social contracts can be built and renewed.
- **[PLEDGE — Politics of Grievance and Democratic Governance](https://www.pledgeproject.eu/)** studies the emotional dynamics of political grievances and democratic governance.
- **[ENDURE — Inequalities, Community Resilience and New Governance Modalities in a Post-Pandemic World](https://www.endure-project.org/)** examines inequalities, community resilience and governance after COVID-19.

**Funding.** CO3 and PLEDGE have been funded in the **Horizon Europe framework of the European Union (2024–27)**. ENDURE was a **Trans-Atlantic Platform funded consortium**; the work at the **University of Helsinki was funded by the Research Council of Finland (2022–25)**.

The original LaclauGPT pipeline was used in the **2024 European Parliament election** research programme to collect and analyse multimodal TikTok and Instagram material across multiple European countries. The present modular framework generalises that work into reusable Data Collection, Data Analysis and Data Visualization components.

<!-- project-background:end -->

## Research philosophy: human-in-the-loop as an assemblage

LaclauGPT uses a deliberately assemblage-based working philosophy of AI:

> **AI = HUMAN + LLM + LANGUAGE + INTERNET**

This is a methodological and philosophical framing, not a settled empirical claim about machine consciousness.

- **HUMAN — interpretation and accountable agency.** Researchers choose questions, define concepts and codebooks, evaluate evidence, resolve ambiguity and remain responsible for conclusions.
- **LLM — learned model plus agentic machinery.** Models may contribute structured proposals, retrieval, comparison and tool use, but their outputs remain fallible and provisional.
- **LANGUAGE — communication protocol and cognitive medium.** Language couples the researcher, model, sources and theoretical concepts, and helps structure the distinctions and relations available to analysis.
- **INTERNET — infrastructure and epistemic environment.** Networks, software, model repositories, databases, APIs and research corpora form part of the practical research system. Retrieved information remains evidence to evaluate.

Human-in-the-loop therefore means more than a final approval step. The human researcher is constitutive of the research process throughout.

## Theoretical and methodological orientation

LaclauGPT treats political meaning as relational, contested and only partially fixed. The system is designed to investigate articulations among actors, demands, identities, signifiers and political frontiers rather than reducing discourse to keywords, topics or sentiment.

Its theoretical concepts include nodal points, floating and empty signifiers, equivalence and difference, collective subjects, antagonistic frontiers, affective investment, ideological formations, myths, imaginaries and hegemonic dynamics. These are evidence-supported analytical roles, not automatic labels.

Important cautions include: **frequency is not hegemony; semantic similarity is not equivalence; negative sentiment is not antagonism; polysemy is not empty signification; and document-level evidence does not automatically establish corpus-level formations.** Abstention is a valid output when evidence is insufficient.

See the **[scientific paper](https://github.com/TomiToivio/LaclauGPT/blob/main/PAPER_DRAFT.md)** and **[theory contract](https://github.com/TomiToivio/LaclauGPT/blob/main/THEORY.md)** for the full conceptual framework.

## This repository

**LaclauGPT Data Collection** is the public, reusable data-acquisition layer of the LaclauGPT ecosystem. This repository contains **collection, capture, normalization, provenance, scheduling and storage-adapter code only**. It prepares auditable source material for later analysis without performing discourse-theoretical interpretation itself.

Its output is the shared canonical record consumed by **[LaclauGPT Data Analysis](https://github.com/TomiToivio/LaclauGPT-Data-Analysis)** and ultimately inspected in **[LaclauGPT Data Visualization](https://github.com/TomiToivio/LaclauGPT-Data-Visualization)**. Project-wide contracts and the scientific rationale belong in the **[LaclauGPT meta-repository](https://github.com/TomiToivio/LaclauGPT)**.

Analysis, simulation, dashboards, research datasets, operational target lists, credentials and machine-specific secrets belong elsewhere.

## Design goals

- Python `src/` layout with a small typed package and CLI.
- One canonical implementation across researcher laptops, Linux servers and agent operation.
- Local-first defaults: filesystem + SQLite + CSV/JSONL work without external services.
- Distributed deployment when configured: MongoDB for records, Redis for coordination/settings/task queues/messaging, and S3-compatible object storage such as CSC Allas for raw/media objects.
- Canonical `source_url` or stable URI-like identity across every backend and module handoff.
- Public-repository hygiene: no research data, target/account lists, browser profiles, cookies, tokens, credentials or real deployment configuration in Git.

## Current runtime and legacy compatibility

> [!IMPORTANT]
> **Development branch:** `main`. Historical `phase-N` branches are archival/compatibility references, not development stages or synchronization targets.

The current `main` branch is the active repository state. The earlier narrow RSS/Atom path below is retained only as a compatibility baseline and rollback reference:

```text
RSS/Atom feeds -> canonical text records -> MongoDB -> Data Analysis
```

The `laclaugpt-server-rss` entry point is the bounded AI26 Laskin RSS collection worker. It reads `[[feed]]` rows from the source manifest and writes through the same canonical `DistributedCaptureSink` used by browser capture, so unattended RSS and localhost browser records share the project-scoped `<project>__records` collection. The older flat helpers remain available as compatibility code and tests, but they are no longer the Laskin cron path.

Example invocation:

```bash
LACLAUGPT_PROJECT_ID=ai26 \
laclaugpt-server-rss \
  --study-config data/config/ai26.yaml \
  --source-manifest data/config/ai26.sources.toml \
  --max-feeds 8 \
  --per-feed-limit 5 \
  --limit 40
```

On Laskin, `scripts/run_ai26_laskin_collect.sh` remains the bounded one-cycle cron wrapper and explicitly refuses browser-enabled runtime configuration. Legacy storage adapters remain documented below only for compatibility and rollback work.

### Legacy MongoDB boundary (shared with Data Analysis)

The legacy collection path and the legacy analysis core share **one** database and **one** collection name. The collection is derived from the project id:

```text
laclaugpt2_<project>_scraper_collection      # e.g. laclaugpt2_ai26_scraper_collection
```

This is deliberately **not** the current distributed collection naming (`<project>__records`). The current pipeline writes nested `CanonicalRecord` documents; the hand-coded legacy analysis core reads flat documents. `src/laclaugpt_data_collection/phase0_mongo.py` is the explicit legacy adapter between the two and can be retired incrementally once the canonical path covers every production source family.

The flat document exposes the fields analysis expects:

```text
document_id, source_url, source_text, source_title, source_date, source_name,
source_type, source_feed_url, source_author, source_categories, content_hash,
project, arena, actor_name, actor_type, ai_formation, political_formation,
country, language, site_name, collected_at
```

Two properties make the boundary safe to run from cron:

- **Identity.** Documents are upserted on the canonical `source_url` (fragments and tracking parameters such as `utm_*`/`fbclid` stripped), so re-collecting an article updates it instead of creating a duplicate the analysis core would analyse twice.
- **Minimality.** The legacy path requires MongoDB only. It opens no Redis connection and no S3/Allas connection, and the existing canonical distributed runner is left intact.

The boundary is pinned by `tests/test_issue_85_phase0_mongo_contract.py`, which asserts the collection name and required field list against the constants the analysis core uses.


## Source-plugin architecture

Collection now has a versioned source-plugin layer around the existing collectors. The architecture is intentionally simple:

```text
SOURCE PLUGINS -> CANONICAL RECORD -> DURABLE STORAGE -> DATA ANALYSIS
```

The "WordPress for social data science" analogy means modular plugin contracts and interoperability. It does **not** merge Collection, Analysis and Visualization into one runtime. Collection can continue running independently on Linux servers and researcher laptops while Analysis runs on suitable GPU/compute infrastructure and Visualization runs locally or on a web server.

`PluginSpec` declares plugin ID/version, source type, configuration schema, authentication, execution modes, retry/identity/raw/media policies and scheduling expectations. `adapt_collector()` wraps existing `Collector.collect()` implementations, while `CollectionRunner` writes canonical records to backend-neutral durable storage before any optional Redis/event notification.

The first incrementally migrated built-ins are RSS and Bluesky; the same adapter is intended for Mastodon, YouTube, Telegram, arXiv, browser-assisted collectors and future external packages.

Inspect the built-in contract without contacting source services:

```bash
laclaugpt-collect plugins list
```

See [`docs/PLUGIN_ARCHITECTURE.md`](docs/PLUGIN_ARCHITECTURE.md) for the plugin API, scheduling model, identity/deduplication rules, media boundary, privacy propagation and Data Analysis handoff.

## Installation

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
```

The `dev` extra is the supported contract for running the full test suite. It includes the test-time RDF/SHACL dependencies used by the knowledge-graph tests. Install the separate `kg` extra when developing or running the optional knowledge-graph backends themselves.

Optional distributed backends:

```bash
python -m pip install -e '.[distributed]'
```

## Deployment profiles

Machine, execution, browser and storage are independent configuration dimensions. See [`docs/DEPLOYMENT_AND_HERMES.md`](docs/DEPLOYMENT_AND_HERMES.md) and [`docs/TWO_MACHINE_SETUP.md`](docs/TWO_MACHINE_SETUP.md) for the manual-researcher-host + cron-collector-host pattern.

Researcher laptop with Firefox capture:

```bash
laclaugpt-collect doctor --profile configs/laptop.example.toml
```

Linux server with local SQLite/filesystem storage:

```bash
laclaugpt-collect doctor --profile configs/server-local.example.toml
```

Linux server with MongoDB + Redis + S3/CSC Allas:

```bash
laclaugpt-collect doctor --profile configs/server.example.toml
```

Generate scheduling examples without modifying cron or systemd:

```bash
laclaugpt-collect schedule cron --command-line "laclaugpt-collect doctor --profile data/config/server.toml"
laclaugpt-collect schedule systemd --command-line "laclaugpt-collect doctor --profile data/config/server.toml"
```

Real target lists, credentials, machine paths and operational schedules belong under ignored `data/`, private operational repositories, environment variables or secret-management systems.

## Storage modes

Local/default:

- canonical records/state: SQLite
- tabular/manual interchange: JSONL/CSV/Pandas-compatible files
- raw payloads/media: local filesystem under `data/`
- coordination/cache: in-process, no Redis required

Distributed:

- canonical records: MongoDB
- coordination/settings/task queues/messaging: Redis
- objects/raw/media: S3-compatible storage such as CSC Allas

Backends are selected independently, so a Linux server may still use SQLite and local files. Redis is infrastructure, not the research-data schema. Backend-specific IDs never replace `source_url`.

When Collection and Analysis run on the same machine, Analysis may read the configured Collection `data/` tree directly. CSV/JSONL remains the manual handoff fallback.

## Canonical record contract

Collection populates the source-side sections of the project-wide canonical record. A simplified example is:

```json
{
  "schema_version": "1.0.0",
  "source_url": "https://example.invalid/post/1",
  "source_native_ids": {"document_id": "platform-stable-id"},
  "source": {
    "platform": "tiktok",
    "author": "example",
    "created_at": "2026-09-15T12:00:00Z",
    "collection_method": "browser-extension",
    "raw_ref": "raw/tiktok/example.ndjson"
  },
  "content": {
    "text": "synthetic example",
    "media_references": []
  },
  "provenance": []
}
```

`NormalizedRecord` remains only a compatibility constructor for older collectors. Persisted output uses the canonical nested record. See [`docs/CANONICAL_RECORD.md`](docs/CANONICAL_RECORD.md).

## Firefox-assisted capture

The Firefox workflow captures supported public platform response bodies and embedded public page state into a localhost backend. The default backend binds to `127.0.0.1:8765`; `firefox-local` configuration is rejected if it attempts a non-loopback bind.

See [`docs/BROWSER_CAPTURE.md`](docs/BROWSER_CAPTURE.md) and [`docs/EXTENSION_PRIVACY.md`](docs/EXTENSION_PRIVACY.md). Browser capture remains researcher-controlled and does not carry credentials or target lists in the extension source.

## Hermes agent operation

Hermes uses the same Settings, canonical record, collector and storage APIs as the CLI. The reusable integration surface is `laclaugpt_data_collection.integrations.hermes`, and the agent skill is [`skills/laclaugpt-data-collection/SKILL.md`](skills/laclaugpt-data-collection/SKILL.md).

Agent inspection and dry-run operations are redacted and offline. Agent-triggered canonical records can be stamped with caller metadata such as `hermes-agent`; agent operation does not create a second schema or collector pipeline.

## Lineage and imports

The architecture consolidates reusable Collection behavior from `TomiToivio/LaclauGPT-Discourse-Analysis`, the historical TikTok Firefox scraper lineage, selected generic collection patterns from `TomiToivio/CyborgAnthropology`, and storage/scheduling ideas from related LaclauGPT repositories. Historical repositories are reference implementations, not architecture templates.

See [`docs/SOURCE_IMPORTS.md`](docs/SOURCE_IMPORTS.md) and [`docs/COLLECTOR_MIGRATION.md`](docs/COLLECTOR_MIGRATION.md) for migration boundaries and provenance.

## Privacy and public-repo rules

Read [`docs/PRIVACY.md`](docs/PRIVACY.md) before adding any source, configuration or fixture. The repository is intended to remain public-safe at every commit.

Never commit `.env`, cookies, browser profiles, HAR/PCAP captures, tokens, passwords, API keys, private URLs, CSC/OpenStack credentials, SSH material, infrastructure state, collected research data, downloaded media, raw API responses, researcher exports, or real participant/account/channel target lists. Tests and examples use synthetic content only.

All runtime and study-specific material belongs under the ignored repository-local `data/` tree or external private infrastructure. See [`docs/RUNTIME_DATA.md`](docs/RUNTIME_DATA.md).

Run the required publication checks locally with:

```bash
python scripts/check_public_tree.py
ruff check .
mypy src/laclaugpt_data_collection/config.py \
  src/laclaugpt_data_collection/models.py \
  src/laclaugpt_data_collection/normalize.py \
  src/laclaugpt_data_collection/storage/base.py \
  src/laclaugpt_data_collection/storage/local.py
pytest
```

The mypy gate covers the stable interoperability/configuration/storage core. Imported platform parsers retain some legacy typing debt and are covered by linting and functional tests.

## Development

The repository uses a narrow package surface: collectors emit canonical records, storage adapters persist them, and orchestration composes the two. Analysis belongs in **[LaclauGPT-Data-Analysis](https://github.com/TomiToivio/LaclauGPT-Data-Analysis)**; researcher-facing dashboards belong in **[LaclauGPT-Data-Visualization](https://github.com/TomiToivio/LaclauGPT-Data-Visualization)**; paper/theory and cross-module architecture belong in **[LaclauGPT](https://github.com/TomiToivio/LaclauGPT)**.
