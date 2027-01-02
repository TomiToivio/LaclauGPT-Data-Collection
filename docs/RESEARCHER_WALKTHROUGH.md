# A researcher's walkthrough of collection

This page follows one item of source material from "we decided to watch this source" to "Analysis can
use it". Every step names the module that does the work, so you can read the code beside the
description. Nothing here is a framework concept: it is the actual path a record takes.

For where every module lives, see the [source-to-collector map](../README.md#where-the-code-lives) in
the README, which is generated from the code and checked in CI.

To run the same path offline, see the [synthetic walkthrough](../examples/synthetic_walkthrough/README.md):
one invented RSS item through mapping, deduplication, the local store and the handoff.

## 0. The decision comes before the code

What to collect is a **sampling decision**, recorded as configuration and provenance, not as a
constant in a parser.

- Study shape: `src/laclaugpt_data_collection/study.py`, `configs/studies/*.yaml`
- Source manifests: `configs/studies/*.sources.example.toml` (the public template; the live one is
  private and layered over it)
- Layering and overrides: `effective_config.py`, `config.py`

Every feed row carries an `arena` and a `source_family`. Both describe **why** a source was sampled.
Neither is ever copied into analysis as a claim about what the source believes — the manifest says so
in its own comments, and `ai26_source_frame.py` holds the few explicit identity corrections.

## 1. Discovery: which sources exist, and which are due

- RSS/Atom: `collectors/rss.py` reads the manifest rows.
- X/Twitter: `collectors/x_apify.py` (optional acquire) and `collectors/platforms/twitter.py` (parse a
  captured response).
- Telegram, Bluesky, Mastodon, arXiv, OpenAlex, podcasts, YouTube: one module each under
  `collectors/`.
- Parliamentary speeches: `collectors/eduskunta.py` searches the Eduskunta API by keyword.
- Publisher pages that refuse a plain HTTP client: `browser_fetch.py`, `publisher_capture.py`.

Discovery is *not* membership. `study_discovery.py` records that one source surfaced another; whether a
record belongs to a study is decided in Analysis Step 0, per study, with evidence.

## 2. Fetching: the request, its retries, and what is kept

- Plain HTTP pages: `web_fetch.py` (bounded, allow-listed).
- Optional text-only backend: `collectors/minet_backend.py` (issue #517) — off unless asked for.
- Browser captures: `capture.py`, `capture_server.py`, `multi_capture_server.py`, `browser.py`.
- Media bytes: `media.py` and `immediate_media.py`. Media is **stored, never interpreted**; the
  analysis firewall (`analysis_state: not_analysed`) is set at ingestion.

Rate limits and retries live with the adapter that has the limits, not in a shared scheduler: what
counts as "too fast" for the Eduskunta API differs from an RSS feed.

Where retry is bounded by orchestration, the budget is declared rather than guessed. On the AI26
Laskin scholarly path, `collector_defaults.retry` in the study config sets `max_attempts`,
`initial_backoff_seconds` and `max_backoff_seconds` (`ai26_laskin_runner.load_collector_retry_policy`;
the `RetryPolicy` defaults are 3 attempts, 1 s base delay and a 30 s cap). Only HTTP 429, 500, 502,
503 and 504 are treated as transient, and the delay is capped exponential backoff
(`ai26_laskin_runner._call_with_retry`, `plugins.RetryPolicy.delay_for`). When the budget is
exhausted the error is re-raised, so the tick records a source failure instead of quietly returning
partial results. A retry does not create a second record: identity is decided downstream by the
dedup key and the canonical `source_url` described in §4.

## 3. Parsing: a response becomes structured data

`collectors/ingest.py` turns one captured response body into normalized records and decides the
platform from the URL. Each platform parser under `collectors/platforms/` knows only its own format;
`collectors/news.py` and `collectors/news_fi_sv.py` hold the mainstream-news rules (keyword in, full
article out, paywall marked).

The rule that keeps this honest: a parser may **fail**, and a failure is recorded rather than papered
over. `map_*` functions raise on non-matching shapes instead of returning a half-filled record.

## 4. Normalization: one envelope for every source

`normalize.py::normalise` produces the stable record envelope; `models.py` defines it;
`canonical.py` is the storage-neutral contract handed to Analysis. Here the decisions that matter are
explicit:

- **language** (`language.py`): detected, declared, or unknown — a declared label is recorded as
  `language_method: source_metadata`, so a declaration never looks like a measurement.
- **source identity** (`source_identity.py`, `attribution.py`): an aggregator is not a publisher, and a
  captured page must be attributable to the source that was actually sampled.
- **original fields are preserved** (`interchange.py`): the raw payload stays next to the normalized
  values.

### What provenance actually records

Every canonical record carries a `provenance` list of `CollectionProvenance` events
(`models.py`); the latest event is the `collection_provenance` property. One event names what
produced the record, when and from what:

- **who/what:** `collector`, `collector_version`, `stage`, `module`, `module_version`, `method`,
  `run_id`, `capture_id`, `git_commit`;
- **where:** `visited_url` (the page the researcher actually sampled) and `api_url` (the API
  endpoint, when one was called); a source identity that differs from these is recorded in
  `metadata`;
- **how the bytes became fields:** `transformations` (for example `nested-speech-map`), plus
  `metadata` for rule-specific evidence such as `date_source`, `text_completeness`, or a
  revision hash;
- **when:** `captured_at` is when the collector took the payload; `created_at` and the source's
  own publication time are separate fields and are never substituted for one another.

The raw payload is kept beside the normalized values (`interchange.py`; `RawCaptureSection`
in `models.py`), with a checksum and content type when available. A second discovery of the
same identity adds another provenance event to the same record — it does not overwrite the
first event (see §5).

## 5. Deduplication: one post, one identity

`canonicalize_source_url` folds host families and drops share parameters, so two discoveries of the
same X post land on one identity; the second is recorded as separate *provenance*, not as a second
document. Independent discoveries stay visible: a post captured by two hosts is one record with two
collection events.

`duplicate_audit.py` measures duplicates that predate the fix. It lists counts and identifiers and
never edits: choosing which copy survives is a research decision, not a script's.

## 6. Storage: local or distributed, behind one interface

`store.py::CollectionStore` writes raw captures, canonical JSONL and manifests; `factory.py` chooses a
local or distributed backend from configuration; `distributed.py` derives the shared keys. Media
state and job leases live in `media_state.py` and `distributed_jobs.py` — a job is *leased*, so two
hosts cannot both claim it, and a lost host's lease expires rather than hanging the queue.

## 7. Handoff to Analysis

`handoff.py` is the contract: which records, with which provenance, at which schema version.
`handoff_runner.py` is the cron-friendly exporter. `analysis_schema_compat.py` converts older records
at the boundary instead of making Analysis carry every historical shape.

The handoff is deliberately boring. If a step needs explaining at this point, it belongs earlier in
this document.

## Exclusions, missing fields and the three handoff states

Missing information is kept as a fact, not repaired:

- **Publication time** (`realtime.source_publication_time`) reads only canonical source
  publication fields. Collection time is never substituted. A record with no parseable source
  time stays in the store and the handoff declares `excluded` with
  `missing_source_publication_time`.
- **Other AI26 exclusions** are named reasons returned by `realtime.analysis_eligibility`:
  `undeclared_x_account` (a browser capture for a handle outside the declared study accounts;
  the record is kept for audit), `before_publication_date_floor`, and
  `future_source_publication_time` (more than 24 hours ahead, allowing for date-only stamps).
  `handoff.py` adds the wrong-Miri-account reason before these checks.
- **Missing fields at parse time** are not turned into half-filled records: `map_*` functions
  raise on a non-matching shape (see §3), and language is recorded as declared
  (`language_method: source_metadata`), detected, or unknown rather than guessed.
- **The handoff has three states** (`handoff.build_handoff`): `ready` with
  `source_ready` or a text-only reason (`ai26_text_only`, `ai26_x_text_only`),
  `waiting_media` while a required media reference has not completed, and `excluded` with
  the reason named above. A `waiting_media` record is not lost; it becomes eligible once the
  reference completes.

## The five rules that make this readable

1. **One module per source family**, and the map in the README is generated from them.
2. **Configuration is data** — a study or a feed is a row, not a branch in a parser.
3. **A failure is recorded**, never silently repaired into a plausible record.
4. **Bytes are stored, not understood** — analysis is Analysis's job.
5. **Deduplication keeps provenance**: one identity, many events.

## Where to look next

| Question | File |
|---|---|
| What runs on this host, and when? | `ai26_laskin_runner.py`, `server_runner.py`, `agents/daily_run.py` |
| Why is this feed in the corpus? | the study's `*.sources.toml` row (`arena`, `source_family`, `sampling_rationale`) |
| Why did a stage stop? | `scripts/check_ai26_runtime.py`, `scripts/audit_ai26_collection_health.py` |
| What is actually in the store? | `corpus_audit.py` (read-only counts and concentration) |
| Are these two records the same post? | `duplicate_audit.py` |
