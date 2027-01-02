## Legacy repository lifecycle — 15 December 2026

Under [umbrella #391](https://github.com/TomiToivio/LaclauGPT/issues/391), [Multimodal-Analysis](https://github.com/TomiToivio/LaclauGPT-Multimodal-Analysis) and [TikTok-Scraper](https://github.com/TomiToivio/LaclauGPT-TikTok-Scraper) are read-only historical research archives, not active development targets. Route all analysis changes to [Data Analysis](https://github.com/TomiToivio/LaclauGPT-Data-Analysis) and collection changes to [Data Collection](https://github.com/TomiToivio/LaclauGPT-Data-Collection). Harvest only missing useful behavior from pinned historical revisions with attribution, license and tests; never write code or schedule maintenance in the archives. Preserve citations and history. EP24 compatibility remains optional; generic core and privacy gates unchanged. GitHub marks both repositories archived. Keep them out of active task queues, periodic jobs and branch-based dependencies.

Collaboratively maintained by Tomi Toivio + LaclauGPT + Language + Internet.

AI (愛) - Don't Collapse The Wave Function!

# LaclauGPT Data Collection

[Project website](https://tomitoivio.github.io/LaclauGPT/) · [Research and citation](https://tomitoivio.github.io/LaclauGPT/research/) · [Read-only demo](https://laclaugpt.site/)

**Other repositories** · [LaclauGPT](https://github.com/TomiToivio/LaclauGPT#readme) · [Data Analysis](https://github.com/TomiToivio/LaclauGPT-Data-Analysis#readme) · [Data Visualization](https://github.com/TomiToivio/LaclauGPT-Data-Visualization#readme)

Combine post-API collection with digital ethnography. Keep the source, collection method and time alongside field notes about what appeared in a feed and how it was encountered.

[Published short-video study](https://hrcak.srce.hr/352155) · [AI contestation draft](https://github.com/TomiToivio/LaclauGPT/blob/main/LaclauGPT_Ideological_Contestation_Over_AI.md) · [HEPP slides, 21 December 2026 (PPTX)](https://github.com/TomiToivio/LaclauGPT/raw/refs/heads/main/docs/assets/HEPP-2026-12-21-LaclauGPT.pptx)

[![CI](https://github.com/TomiToivio/LaclauGPT-Data-Collection/actions/workflows/ci.yml/badge.svg)](https://github.com/TomiToivio/LaclauGPT-Data-Collection/actions/workflows/ci.yml)

[![DOI](https://zenodo.org/badge/github/1371767578.svg)](https://doi.org/10.5281/zenodo.24714908)

[![Read the paper](https://img.shields.io/badge/Publication-Read%20the%20paper-blue)](https://hrcak.srce.hr/352155)

## Software citation and archival

LaclauGPT releases are archived in Zenodo.

- Software DOI: https://doi.org/10.5281/zenodo.24714908
- Citation metadata: [CITATION.cff](CITATION.cff)

Acquire, extract and normalize public digital research material into canonical records with source identity and provenance. Collection does not perform discourse analysis.

<!-- shared-description:start -->
**LaclauGPT** is the research hub of **Discourse Machine** — the Anarcho-Computational/Discourse-Theoretical
Machine (AC/DT) — an open-source pipeline for collecting, analysing and visualising research data.
[Tomi Toivio](https://orcid.org/0000-0002-1335-0478) created it in
[HEPP at the University of Helsinki](https://www.helsinki.fi/en/conferences/emotions-populism-and-polarised-politics-media-and-culture)
for the 2024 European Parliament election study (EP24). It brings social science and social data science
together through multimodality, Laclau and Mouffe's discourse theory, and large language models.

Credit the collective research design separately from software authorship. [Palonen et al.](https://doi.org/10.20901/an.23.06)
describe AC/DT as an interpretive practice. Drawing on Feyerabend, researchers choose and revise methods as the
material and research question demand. In EP24, researchers observed what curated feeds showed during a
common collection period, kept field notes and used computational annotation to revisit the videos. A feed
observation, an LLM annotation and a researcher's interpretation each have a different evidential status.
Preserve those distinctions when documenting how a political claim was inferred from speech, images or sound.
The paper credits researchers from [CO3](https://www.co3socialcontract.eu/), [PLEDGE](https://www.pledgeproject.eu/),
[MORES](https://mores-horizon.eu/about) and [ENDURE](https://www.endure-project.org/project/index.html). See
[Palonen et al., pp. 168–171](https://hrcak.srce.hr/file/508014) and the
[Helka record](https://helka.helsinki.fi/permalink/358UOH_INST/1ict7no/cdi_crossref_primary_10_20901_an_23_06).
<!-- shared-description:end -->

**Programming-language policy** (owner decision 2027-01-02; #415): the Python-first three-tier hierarchy in [docs/LANGUAGE_POLICY.md](https://github.com/TomiToivio/LaclauGPT/blob/main/docs/LANGUAGE_POLICY.md); the same hierarchy is carried in this repository's [AGENTS.md](AGENTS.md).


## Research projects

| Project | Status | Focus |
| --- | --- | --- |
| AI26 | Active | Ideological contestation over AI; longitudinal research |
| FI27 | Planned / disabled | Finnish parliamentary election discourse |
| EP24 | Historical | European Parliament elections; multimodal methodological case |

One generic pipeline is the approved direction: projects are versioned configurations and research views, not software forks. Multi-project support is being introduced incrementally; AI26 remains the active runtime. FI27 is not yet activated and restricted EP24 data remain separate. [Multi-project architecture](https://github.com/TomiToivio/LaclauGPT/blob/main/docs/architecture/MULTI_PROJECT_RESEARCH.md).

A post is captured once by canonical `source_url`; independent discoveries are separate provenance events. A Finnish politician discussing AI may belong to both AI26 and FI27 after Analysis Step 0 independently assesses each active study. Discovery alone does not establish membership. See [multi-study discovery](docs/MULTI_STUDY_DISCOVERY.md) for the opt-in adapter and disabled FI27 configuration.

## The pipeline

| Repository | Responsibility |
| --- | --- |
| [LaclauGPT](https://github.com/TomiToivio/LaclauGPT) | Research hub, theory, manuscript and shared contracts |
| [Data Collection](https://github.com/TomiToivio/LaclauGPT-Data-Collection) | Acquire and normalize source material and provenance |
| [Data Analysis](https://github.com/TomiToivio/LaclauGPT-Data-Analysis) | Evidence-linked LLM-assisted discourse analysis |
| [Data Visualization](https://github.com/TomiToivio/LaclauGPT-Data-Visualization) | Explore, visualize and review analytical results |

`Collection → Analysis → Visualization` · Shared [canonical data contract](https://github.com/TomiToivio/LaclauGPT/blob/main/docs/CANONICAL_DATA_CONTRACT.md).

New here? [A researcher's walkthrough of collection](docs/RESEARCHER_WALKTHROUGH.md) follows one record from source decision to analysis handoff.

## Research and methodology

- [Four manuscripts](https://github.com/TomiToivio/LaclauGPT/blob/main/docs/PUBLICATION_PLAN.md) — separate unpublished publications, written and edited only by Tomi Toivio; only the [AI26 project plan](https://github.com/TomiToivio/LaclauGPT/blob/main/LaclauGPT_Ideological_Contestation_Over_AI.md) is due 31 December 2026; the other three deadlines are TBD.
- [Theory and methodology](https://github.com/TomiToivio/LaclauGPT/blob/main/THEORY.md) — Ernesto Laclau and Chantal Mouffe, supported by computational social science.
- [Roadmap](https://github.com/TomiToivio/LaclauGPT/blob/main/docs/ROADMAP.md).

Software evolves continuously on `main`; historical phase labels are archival, not milestones. Model outputs are provisional evidence-linked interpretations for human review, not autonomous scientific conclusions. Keep research data, credentials and private operational configuration outside public Git.

## Citation

Palonen, M. E. E., Alekseev, A., Toivio, T., Koljonen, J., Carrilho, K., & Agarwal, V. (2026). Studying the 2024 European Elections through Short Videos: An AC/DT Approach. *Anali Hrvatskog politološkog društva*, 23(1). [https://doi.org/10.20901/an.23.06](https://doi.org/10.20901/an.23.06).

See [CITATION.cff](CITATION.cff) for machine-readable citation metadata and software version. The published article is distinct from the current unpublished manuscript.

<!-- source-map:begin -->

## Where the code lives

Generated by `python tools/source_map.py` and checked in CI; if the table disagrees with the
code, `python tools/source_map.py --check` fails. Every module in `collectors/` must be
classified, so a new source cannot arrive without saying what it is.

### Directory guide

| Group | What it is for | Modules |
| --- | --- | --- |
| **Runners and schedules (start here to see what actually runs)** | Each entry point is a bounded run with its own host assumptions; none of them is a library. | [ai26_laskin_runner.py](src/laclaugpt_data_collection/ai26_laskin_runner.py), [ai26_localhost_collect.py](src/laclaugpt_data_collection/ai26_localhost_collect.py), [ai26_browser.py](src/laclaugpt_data_collection/ai26_browser.py), [server_runner.py](src/laclaugpt_data_collection/server_runner.py), [fi27_eduskunta_cycle.py](src/laclaugpt_data_collection/fi27_eduskunta_cycle.py), [brazil26_browser.py](src/laclaugpt_data_collection/brazil26_browser.py), [brazil26_localhost_collect.py](src/laclaugpt_data_collection/brazil26_localhost_collect.py), [agents/daily_run.py](src/laclaugpt_data_collection/agents/daily_run.py), [media_runner.py](src/laclaugpt_data_collection/media_runner.py), [distributed_media_runner.py](src/laclaugpt_data_collection/distributed_media_runner.py), [handoff_runner.py](src/laclaugpt_data_collection/handoff_runner.py), [field_report_cli.py](src/laclaugpt_data_collection/field_report_cli.py), [cli.py](src/laclaugpt_data_collection/cli.py) |
| **Configuration and studies** | Configuration is layered (env → private dir → manifest). Studies are versioned data, not code forks. | [config.py](src/laclaugpt_data_collection/config.py), [effective_config.py](src/laclaugpt_data_collection/effective_config.py), [study.py](src/laclaugpt_data_collection/study.py), [study_discovery.py](src/laclaugpt_data_collection/study_discovery.py), [background_knowledge.py](src/laclaugpt_data_collection/background_knowledge.py), [entity_match.py](src/laclaugpt_data_collection/entity_match.py), [codebook_scope.py](src/laclaugpt_data_collection/codebook_scope.py), [unified_tags.py](src/laclaugpt_data_collection/unified_tags.py), [profiles.py](src/laclaugpt_data_collection/profiles.py), [config_cli.py](src/laclaugpt_data_collection/config_cli.py), [redis_config_cli.py](src/laclaugpt_data_collection/redis_config_cli.py) |
| **Access control for remote capture** | A remote browser is authenticated on every request: scoped, short-lived, revocable tokens plus a membership check, never a shared key in the add-on. | [de_access.py](src/laclaugpt_data_collection/de_access.py) |
| **Records, normalization and the analysis handoff** | The canonical record is the only thing Analysis sees; everything here protects that contract. | [models.py](src/laclaugpt_data_collection/models.py), [url_registry.py](src/laclaugpt_data_collection/url_registry.py), [promotion.py](src/laclaugpt_data_collection/promotion.py), [canonical.py](src/laclaugpt_data_collection/canonical.py), [normalize.py](src/laclaugpt_data_collection/normalize.py), [source_record_compat.py](src/laclaugpt_data_collection/source_record_compat.py), [interchange.py](src/laclaugpt_data_collection/interchange.py), [handoff.py](src/laclaugpt_data_collection/handoff.py), [analysis_schema_compat.py](src/laclaugpt_data_collection/analysis_schema_compat.py), [source_record_compat.py](src/laclaugpt_data_collection/source_record_compat.py), [language.py](src/laclaugpt_data_collection/language.py), [attribution.py](src/laclaugpt_data_collection/attribution.py), [source_identity.py](src/laclaugpt_data_collection/source_identity.py), [field_reports.py](src/laclaugpt_data_collection/field_reports.py), [ethnography_session.py](src/laclaugpt_data_collection/ethnography_session.py) |
| **Storage, queue and distributed state** | Local or distributed backends behind one interface; jobs are leased, not fired and forgotten. | [store.py](src/laclaugpt_data_collection/store.py), [queue_expiry.py](src/laclaugpt_data_collection/queue_expiry.py), [factory.py](src/laclaugpt_data_collection/factory.py), [distributed.py](src/laclaugpt_data_collection/distributed.py), [distributed_jobs.py](src/laclaugpt_data_collection/distributed_jobs.py), [distributed_capture.py](src/laclaugpt_data_collection/distributed_capture.py), [distributed_sync.py](src/laclaugpt_data_collection/distributed_sync.py), [media_state.py](src/laclaugpt_data_collection/media_state.py), [redis_control.py](src/laclaugpt_data_collection/redis_control.py), [realtime.py](src/laclaugpt_data_collection/realtime.py), [messaging.py](src/laclaugpt_data_collection/messaging.py) |
| **Media and raw captures** | Media is fetched, archived and replayed; it is never interpreted here. | [media.py](src/laclaugpt_data_collection/media.py), [immediate_media.py](src/laclaugpt_data_collection/immediate_media.py), [ai26_attachment_archive.py](src/laclaugpt_data_collection/ai26_attachment_archive.py), [raw_replay.py](src/laclaugpt_data_collection/raw_replay.py), [capture.py](src/laclaugpt_data_collection/capture.py), [capture_server.py](src/laclaugpt_data_collection/capture_server.py), [multi_capture_server.py](src/laclaugpt_data_collection/multi_capture_server.py), [browser.py](src/laclaugpt_data_collection/browser.py), [browser_fetch.py](src/laclaugpt_data_collection/browser_fetch.py), [publisher_capture.py](src/laclaugpt_data_collection/publisher_capture.py), [web_fetch.py](src/laclaugpt_data_collection/web_fetch.py), [web_discovery.py](src/laclaugpt_data_collection/web_discovery.py) |
| **Verification and auditing** | Read-only checks: they exist to make a quiet failure loud. | [ai26_verification.py](src/laclaugpt_data_collection/ai26_verification.py), [corpus_audit.py](src/laclaugpt_data_collection/corpus_audit.py), [duplicate_audit.py](src/laclaugpt_data_collection/duplicate_audit.py), [manifest_drift.py](src/laclaugpt_data_collection/manifest_drift.py), [evaluation_frame.py](src/laclaugpt_data_collection/evaluation_frame.py), [ai26_local_reconcile.py](src/laclaugpt_data_collection/ai26_local_reconcile.py), [arena_backfill.py](src/laclaugpt_data_collection/arena_backfill.py), [ai26_arena_coverage.py](src/laclaugpt_data_collection/ai26_arena_coverage.py) |
| **Domain support** | Source-family rules that are decisions about the research, not plumbing. | [collectors/aiid.py](src/laclaugpt_data_collection/collectors/aiid.py), [eduskunta.py](src/laclaugpt_data_collection/eduskunta.py), [collectors/eduskunta.py](src/laclaugpt_data_collection/collectors/eduskunta.py), [collectors/news_fi_sv.py](src/laclaugpt_data_collection/collectors/news_fi_sv.py), [source_allowlist.py](src/laclaugpt_data_collection/source_allowlist.py), [source_budget.py](src/laclaugpt_data_collection/source_budget.py), [ai26_source_frame.py](src/laclaugpt_data_collection/ai26_source_frame.py), [rss_body_enrichment.py](src/laclaugpt_data_collection/rss_body_enrichment.py) |
| **Compatibility and optional integrations** | Kept deliberately thin: read a legacy shape, convert it, stop. | [source_record_compat.py](src/laclaugpt_data_collection/source_record_compat.py), [acdt_compat.py](src/laclaugpt_data_collection/acdt_compat.py), [phase0_mongo.py](src/laclaugpt_data_collection/phase0_mongo.py), [plugins.py](src/laclaugpt_data_collection/plugins.py), [kg.py](src/laclaugpt_data_collection/kg.py), [rag.py](src/laclaugpt_data_collection/rag.py), [deployment.py](src/laclaugpt_data_collection/deployment.py) |

### Source-to-collector map

| Collector | Kind | What it does | Imported by |
| --- | --- | --- | --- |
| [aiid.py](src/laclaugpt_data_collection/collectors/aiid.py) | Source adapter | AI Incident Database (AIID) snapshot collector (#AIID). | `scripts/aiid_feed_collect.py`, `scripts/aiid_snapshot_ingest.py`, `tests/test_aiid_collector.py` |
| [arxiv.py](src/laclaugpt_data_collection/collectors/arxiv.py) | Source adapter | arXiv search adapter with optional PDF references. | `src/laclaugpt_data_collection/ai26_laskin_runner.py`, `src/laclaugpt_data_collection/plugins.py`, `tests/test_issue_110_arxiv_documents.py` |
| [base.py](src/laclaugpt_data_collection/collectors/base.py) | Shared: collector protocol | Collector interfaces shared by source adapters. | `src/laclaugpt_data_collection/ai26_laskin_runner.py`, `src/laclaugpt_data_collection/ai26_localhost_collect.py`, `src/laclaugpt_data_collection/brazil26_localhost_collect.py` |
| [bluesky.py](src/laclaugpt_data_collection/collectors/bluesky.py) | Source adapter | Public Bluesky/XRPC collector. | `src/laclaugpt_data_collection/ai26_laskin_runner.py`, `src/laclaugpt_data_collection/plugins.py`, `tests/test_issue_294_language_labels.py` |
| [documents.py](src/laclaugpt_data_collection/collectors/documents.py) | Shared: document/PDF extraction | Local document/PDF ingestion helpers. | `tests/test_issue_110_arxiv_documents.py`, `tests/test_legacy_collectors.py` |
| [eduskunta.py](src/laclaugpt_data_collection/collectors/eduskunta.py) | Source adapter | Finnish Parliament keyword-selected speech collector (#558). | `src/laclaugpt_data_collection/ai26_laskin_runner.py`, `src/laclaugpt_data_collection/fi27_eduskunta_cycle.py`, `tests/test_issue558_eduskunta.py` |
| [ingest.py](src/laclaugpt_data_collection/collectors/ingest.py) | Shared: captured-response ingestion | Convert one captured response body into normalized LaclauGPT records. | `src/laclaugpt_data_collection/browser.py`, `tests/test_capture_pipeline.py`, `tests/test_ingest.py` |
| [mastodon.py](src/laclaugpt_data_collection/collectors/mastodon.py) | Source adapter | Mastodon collection using public/authenticated Mastodon APIs. | `src/laclaugpt_data_collection/ai26_laskin_runner.py`, `src/laclaugpt_data_collection/plugins.py`, `tests/test_issue_208_mastodon_actor.py` |
| [minet_backend.py](src/laclaugpt_data_collection/collectors/minet_backend.py) | Shared: optional fetch backend | Minet as an optional, text-only fetch backend (issue #517). | `scripts/collect_minet_pages.py`, `tests/test_issue_517_minet_backend.py` |
| [news.py](src/laclaugpt_data_collection/collectors/news.py) | Source adapter | Text-only mainstream news RSS adapters (#553). | `src/laclaugpt_data_collection/collectors/eduskunta.py`, `src/laclaugpt_data_collection/server_runner.py`, `tests/test_issue553_news.py` |
| [news_fi_sv.py](src/laclaugpt_data_collection/collectors/news_fi_sv.py) | Source adapter | Finnish and Swedish mainstream AI news: keywords in, full articles out (#553). | `scripts/collect_news_fi_sv.py`, `tests/test_issue553_news_collector.py`, `tests/test_issue553_source_table.py` |
| [news_sources.py](src/laclaugpt_data_collection/collectors/news_sources.py) | Shared: news source table | The five mainstream news sources, in one table (#553). | `src/laclaugpt_data_collection/collectors/news.py`, `src/laclaugpt_data_collection/collectors/news_fi_sv.py`, `tests/test_issue553_source_table.py` |
| [openalex.py](src/laclaugpt_data_collection/collectors/openalex.py) | Source adapter | OpenAlex search adapter (#442). | `src/laclaugpt_data_collection/ai26_laskin_runner.py`, `tests/test_issue442_openalex_backend.py`, `tests/test_issue_779_collection_method.py` |
| [podcast.py](src/laclaugpt_data_collection/collectors/podcast.py) | Source adapter | Podcast transcript collector (#450). | `src/laclaugpt_data_collection/ai26_laskin_runner.py`, `tests/test_issue450_podcast_transcript.py`, `tests/test_issue_494_transcript_index.py` |
| [rss.py](src/laclaugpt_data_collection/collectors/rss.py) | Source adapter | Fetch RSS/Atom entries and preserve source text and sampling provenance. | `src/laclaugpt_data_collection/agents/cyborg_anthropologist.py`, `src/laclaugpt_data_collection/ai26_laskin_runner.py`, `src/laclaugpt_data_collection/collectors/aiid.py` |
| [spool.py](src/laclaugpt_data_collection/collectors/spool.py) | Shared: offline directory spool | Privacy-safe offline directory spool for laptop/HPC collection workflows. | `tests/test_legacy_collectors.py` |
| [telegram.py](src/laclaugpt_data_collection/collectors/telegram.py) | Source adapter | Telegram/Telethon adapter with runtime-only credentials and sessions. | `src/laclaugpt_data_collection/ai26_laskin_runner.py`, `src/laclaugpt_data_collection/plugins.py`, `tests/test_grassroots_telegram.py` |
| [threads.py](src/laclaugpt_data_collection/collectors/threads.py) | Source adapter | Bounded public Threads keyword discovery, restricted to an approved organization. | `src/laclaugpt_data_collection/ai26_laskin_runner.py`, `tests/test_grassroots_threads.py` |
| [x_apify.py](src/laclaugpt_data_collection/collectors/x_apify.py) | Source adapter | Optional X/Twitter acquisition via Apify. | `tests/test_legacy_collectors.py` |
| [youtube.py](src/laclaugpt_data_collection/collectors/youtube.py) | Source adapter | YouTube metadata and published transcript collection. | `src/laclaugpt_data_collection/ai26_laskin_runner.py`, `src/laclaugpt_data_collection/plugins.py`, `tests/test_grassroots_youtube.py` |
| [common.py](src/laclaugpt_data_collection/collectors/platforms/common.py) | Shared: parser helpers | Small shared helpers for LaclauGPT-native platform parsers. | `src/laclaugpt_data_collection/collectors/platforms/instagram.py`, `src/laclaugpt_data_collection/collectors/platforms/tiktok.py`, `src/laclaugpt_data_collection/collectors/platforms/tiktok_extras.py` |
| [instagram.py](src/laclaugpt_data_collection/collectors/platforms/instagram.py) | Source adapter (capture parser) | LaclauGPT-native Instagram parser. | `tests/test_instagram_parser.py` |
| [tiktok.py](src/laclaugpt_data_collection/collectors/platforms/tiktok.py) | Source adapter (capture parser) | LaclauGPT-native TikTok parser. | `tests/test_issue771_legacy_harvest_contract.py`, `tests/test_issue_568_tiktok_pilot.py`, `tests/test_tiktok_archive_contract.py` |
| [tiktok_extras.py](src/laclaugpt_data_collection/collectors/platforms/tiktok_extras.py) | Source adapter (capture parser) | TikTok auxiliary capture parsers (comments, user details, hashtag details). | `src/laclaugpt_data_collection/capture_server.py`, `src/laclaugpt_data_collection/collectors/ingest.py`, `src/laclaugpt_data_collection/multi_capture_server.py` |
| [twitter.py](src/laclaugpt_data_collection/collectors/platforms/twitter.py) | Source adapter (capture parser) | LaclauGPT-native X/Twitter parser. | `tests/test_x_parser.py` |

A source adapter fetches and normalizes; a capture parser turns a stored browser response into
records. Neither decides what a record *means*: relevance is Analysis Step 0's job, per study.

<!-- source-map:end -->

### Check one synthetic record

Follow the source URL and legacy identifier through the storage adapters. A successful round trip preserves both. Media references remain pointers, so no download is needed.

From the repository root with dependencies installed, run
`python tools/verify_contracts.py`. The [checker](tools/verify_contracts.py)
reads [the invented record](tests/fixtures/canonical_parity_v1.json).
The last line should read `all Collection contract checks passed`.
If the input check fails, compare your copy with the example before interpreting any results.

AI (愛) - Don't Collapse The Wave Function!

## Simplified collection core (development)

The isolated [TikTok collector](collection/tiktok/README.md) is the new small collection path for issue #581. Start with [ingest.py](collection/tiktok/ingest.py), [scraper.py](collection/tiktok/scraper.py), [schema.py](collection/tiktok/schema.py), and [database.py](collection/tiktok/database.py). Its frozen sixteen-field schema keeps source-specific details inside `source_json`. The existing collectors above are unchanged; the new collector is intended for the NooPunk-only pilot, not other hosts.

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

## Start collecting

AI26 is currently text-first. The bounded RSS worker is `laclaugpt-server-rss`; browser capture and scheduled workers write through the canonical storage boundary. Existing production namespaces and settings remain unchanged.

## Where to read the Python code

Start with the implementation file, not the scheduler. The table maps implemented sources (including optional and compatibility adapters); it is **not** a list of enabled production sources. AI26 is the only active study, and its private manifest determines which sources actually run.

| Source | Main Python file | Start reading at |
| --- | --- | --- |
| RSS / Atom | [`collectors/rss.py`](src/laclaugpt_data_collection/collectors/rss.py) | `RSSCollector.collect; _entry_to_record` |
| X / Twitter browser capture | [`collectors/platforms/twitter.py`](src/laclaugpt_data_collection/collectors/platforms/twitter.py) | `capture; map_item` |
| Instagram browser capture | [`collectors/platforms/instagram.py`](src/laclaugpt_data_collection/collectors/platforms/instagram.py) | `capture; map_item` |
| TikTok browser capture | [`collectors/platforms/tiktok.py`](src/laclaugpt_data_collection/collectors/platforms/tiktok.py) | `capture; map_item` |
| TikTok auxiliary records (compatibility) | [`collectors/platforms/tiktok_extras.py`](src/laclaugpt_data_collection/collectors/platforms/tiktok_extras.py) | `capture; to_record` |
| Bluesky | [`collectors/bluesky.py`](src/laclaugpt_data_collection/collectors/bluesky.py) | `BlueskyCollector.collect` |
| Mastodon | [`collectors/mastodon.py`](src/laclaugpt_data_collection/collectors/mastodon.py) | `MastodonCollector.collect` |
| Telegram (optional) | [`collectors/telegram.py`](src/laclaugpt_data_collection/collectors/telegram.py) | `TelegramCollector.collect` |
| X via Apify (optional) | [`collectors/x_apify.py`](src/laclaugpt_data_collection/collectors/x_apify.py) | `XApifyCollector.collect` |
| YouTube published text | [`collectors/youtube.py`](src/laclaugpt_data_collection/collectors/youtube.py) | `YouTubeCollector.collect` |
| Podcast transcripts | [`collectors/podcast.py`](src/laclaugpt_data_collection/collectors/podcast.py) | `PodcastTranscriptCollector.collect` |
| arXiv | [`collectors/arxiv.py`](src/laclaugpt_data_collection/collectors/arxiv.py) | `ArxivCollector.collect` |
| OpenAlex | [`collectors/openalex.py`](src/laclaugpt_data_collection/collectors/openalex.py) | `OpenAlexCollector.collect` |
| Finnish parliamentary speeches | [`collectors/eduskunta.py`](src/laclaugpt_data_collection/collectors/eduskunta.py) | `collect_speeches` |
| Finnish/Swedish news | [`collectors/news.py`](src/laclaugpt_data_collection/collectors/news.py) | `collect_news` |
| News extraction and translation | [`collectors/news_fi_sv.py`](src/laclaugpt_data_collection/collectors/news_fi_sv.py) | `extract_body; build_record_data` |
| Web pages | [`web_fetch.py`](src/laclaugpt_data_collection/web_fetch.py) | `fetch_html_page; fetch_web_child` |
| Documents (optional) | [`collectors/documents.py`](src/laclaugpt_data_collection/collectors/documents.py) | `extract_document` |
| Minet (optional transport) | [`collectors/minet_backend.py`](src/laclaugpt_data_collection/collectors/minet_backend.py) | `fetch_pages` |

### Repository directory guide

| Path | Responsibility |
| --- | --- |
| [collectors/](src/laclaugpt_data_collection/collectors/) | Source-specific fetching, parsing and mapping |
| [collectors/platforms/](src/laclaugpt_data_collection/collectors/platforms/) | Browser response parsers; shared helpers in `common.py` |
| [browser/](browser/) | Browser extension and capture transport |
| [extraction/](src/laclaugpt_data_collection/extraction/) | Shared document and HTML extraction |
| [storage/](src/laclaugpt_data_collection/storage/) | Canonical persistence and storage interfaces |
| [configs/](configs/) | Public-safe example configuration; never real credentials |
| [scripts/](scripts/) | Operational checks, launchers, backfills and maintenance |
| [tests/](tests/) | Synthetic fixtures and regression tests |
| [docs/](docs/) | Research contracts and operational guidance |

### Follow one record

1. **Discovery and scheduling:** [server_runner.py](src/laclaugpt_data_collection/server_runner.py) selects configured RSS feeds; [ai26_laskin_runner.py](src/laclaugpt_data_collection/ai26_laskin_runner.py) dispatches non-browser jobs. Browser events enter [capture_server.py](src/laclaugpt_data_collection/capture_server.py); [collectors/ingest.py](src/laclaugpt_data_collection/collectors/ingest.py) routes captured responses to their source parser. Optional sources do not become active merely because their adapters exist.
2. **Fetch and parse:** open the relevant source file above. For example RSS fetches a feed, maps each entry, retains publication time and language evidence, and distinguishes a publisher-provided body from an excerpt. [web_discovery.py](src/laclaugpt_data_collection/web_discovery.py) and [rss_body_enrichment.py](src/laclaugpt_data_collection/rss_body_enrichment.py) support web discovery and article text enrichment.
3. **Normalize:** [models.py](src/laclaugpt_data_collection/models.py) defines the canonical record and compatibility constructor; [normalize.py](src/laclaugpt_data_collection/normalize.py) maps browser parser output into that record. Do not invent missing publication times or text.
4. **Identify and persist:** [distributed_capture.py](src/laclaugpt_data_collection/distributed_capture.py) handles distributed ingestion; [storage/mongodb.py](src/laclaugpt_data_collection/storage/mongodb.py) and [storage/remote.py](src/laclaugpt_data_collection/storage/remote.py) implement persistence. The stable canonical source URL identifies the post, not the database ID. [study_discovery.py](src/laclaugpt_data_collection/study_discovery.py) records opt-in independent discovery events without deciding project membership.
5. **Handoff:** [handoff.py](src/laclaugpt_data_collection/handoff.py) builds analysis-ready routing and revision metadata. Analysis Step 0, not Collection, assesses relevance or membership. Redis coordinates workers; MongoDB persists records. AI26 remains text-only with no Allas/S3 requirement.

The simple source files are the readability target; keep scheduling, retries, distributed storage and compatibility boundaries separate. Historical identifiers and adapters are not new deployment targets.

Run one invented RSS item through these same functions offline — map and validate, deduplicate,
store in SQLite and build the Analysis handoff, plus one excluded item:
[`examples/synthetic_walkthrough/`](examples/synthetic_walkthrough/README.md).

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

For detailed previous operational instructions, consult the [README history](https://github.com/TomiToivio/LaclauGPT-Data-Collection/commits/main/README.md) and [repository documentation](docs/). Current configuration and agent rules take precedence.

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

## Branch model: main is the development branch until a stable version (2026-12-11)

- **`main` is the up-to-date development and integration branch.** There is no separate integration branch: reviewed pull requests land on `main`, and `main` is the state every agent reads before starting work.
- **`main` becomes stable only when Tomi declares a stable version.** Until then `main` is development; production and reproducible research use a pinned, validated commit or release, and `main` is never deployed automatically.
- **Development branches are named after the issue: `issue-<n>`** (for example `issue-743`), cut from current `main` with one reviewed pull request against `main`. Do not open a second branch for an issue that already has one; work that needs its own branch needs its own issue.
- **All agents working an issue collaborate in that same `issue-<n>` branch.** Fetch it before your first commit, continue on it instead of creating a parallel branch, and push early; check the issue comments before starting and before pushing, state which files you are touching, and pull before you push. Two branches for one issue are two half-answers the reviewer has to join by hand.
- **`develop` and `development` are retired.** Their history is preserved; they are not advanced, synchronized, branched from or merged into, and no pull request targets them.
- **`stable` is reserved** for a version Tomi explicitly declares after validation.
- Agents must not commit directly to `main`, merge their own PRs without human review, or force-push shared branches. Run the existing quality gates and relevant integration tests before requesting review.
- Historical `phase-*`, `feature/*` and legacy branches are archival: read them for history, never develop on them. Manuscript ownership and all privacy, provenance and TOMI-LOCKED rules remain unchanged.
