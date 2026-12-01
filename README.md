# LaclauGPT Data Collection

[![CI](https://github.com/TomiToivio/LaclauGPT-Data-Collection/actions/workflows/ci.yml/badge.svg)](https://github.com/TomiToivio/LaclauGPT-Data-Collection/actions/workflows/ci.yml)

[![DOI](https://zenodo.org/badge/github/1371767578.svg)](https://doi.org/10.5281/zenodo.24714908)

[![Read the paper](https://img.shields.io/badge/Publication-Read%20the%20paper-blue)](https://hrcak.srce.hr/352155)

## Software citation and archival

LaclauGPT releases are archived in Zenodo.

- Software DOI: https://doi.org/10.5281/zenodo.24714908
- Citation metadata: [CITATION.cff](CITATION.cff)

Acquire, extract and normalize public digital research material into canonical records with source identity and provenance. Collection does not perform discourse analysis.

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

## Research and methodology

- [Current paper draft](https://github.com/TomiToivio/LaclauGPT/blob/main/PAPER_DRAFT.md) — unpublished, written and edited only by Tomi Toivio.
- [Theory and methodology](https://github.com/TomiToivio/LaclauGPT/blob/main/THEORY.md) — Ernesto Laclau and Chantal Mouffe, supported by computational social science.
- [Research website](https://tomitoivio.github.io/LaclauGPT/) · [Roadmap](https://github.com/TomiToivio/LaclauGPT/blob/main/docs/ROADMAP.md).

Software evolves continuously on `main`; historical phase labels are archival, not milestones. Model outputs are provisional evidence-linked interpretations for human review, not autonomous scientific conclusions. Keep research data, credentials and private operational configuration outside public Git.

## Citation

Palonen, M. E. E., Alekseev, A., Toivio, T., Koljonen, J., Carrilho, K., & Agarwal, V. (2026). Studying the 2024 European Elections through Short Videos: An AC/DT Approach. *Anali Hrvatskog politološkog društva*, 23(1). [https://doi.org/10.20901/an.23.06](https://doi.org/10.20901/an.23.06).

See [CITATION.cff](CITATION.cff) for machine-readable citation metadata and software version. The published article is distinct from the current unpublished manuscript.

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
