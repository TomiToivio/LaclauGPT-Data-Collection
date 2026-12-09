# AI Incident Database (AIID) — collection

Source: [incidentdatabase.ai](https://incidentdatabase.ai/), the AI Incident Database maintained by the
Responsible AI Collaborative.

Collector: `src/laclaugpt_data_collection/collectors/aiid.py` (`AIIDFeedCollector` and `load_snapshot`)
Feed script: `scripts/aiid_feed_collect.py` (collect this first)
Snapshot script: `scripts/aiid_snapshot_ingest.py` (collect this for completeness)
Tests: `tests/test_aiid_collector.py`

## Why this source, and what it is not

The AIID is a curated record of **reported** AI harms: incidents, the publisher reports that document them, and
a CSET taxonomy of classifications. For this project it is not a news feed. It is a dated, structured corpus of
*claims that an AI system caused harm*, which is what a discourse analysis of AI actually needs to contrast
with all the claims that AI is harmless, inevitable or beneficial.

Two epistemic facts are encoded in every record rather than left to the reader:

- an incident's title and description are the **AIID editor's summary** (`text_source: aiid_editor_summary`);
- its deployer, developer and harmed-party fields are **allegations** (`attribution_status: alleged`).

A downstream claim must not be able to harden either into a finding by forgetting where it came from.

## Order of collection: the feed first, the snapshots second

Two interfaces are usable and they answer different questions. Collect the **feed** first, because it is one
unauthenticated request and it tells you what changed; take a **snapshot** when a corpus needs completeness or
a citable denominator.

Measured on 2026-12-09:

| | RSS feed | Weekly snapshot |
|---|---|---|
| URL | `https://incidentdatabase.ai/rss.xml` | `backup-<timestamp>.tar.bz2` from `/research/snapshots/` |
| Size | 89,960 bytes, one request | 166 MB, one download |
| Window | the **100 most recent reports** (2026-12-03 → 2026-12-08 in the run), `lastBuildDate` 2026-12-09 19:00 GMT | the whole database: 1,869 incidents, 7,583 reports, 2,990 classifications |
| Grain | one **report** | incidents *and* reports *and* classifications |
| Identity | report UUID in `guid`, publisher article in `link`, incident#report in the description's citation | numeric `report_number`, `incident_id`, membership arrays |
| Machine terms | none — RSS 2.0 over a public URL | none — a `mongodump` archive |

```bash
# cheaper, incremental: 100 reports, no snapshot needed
python scripts/aiid_feed_collect.py --out data/aiid/feed-2026-12-09
```

A feed record stores the **editor's note** as text and the publisher's URL as identity, with
`text_source: aiid_editor_note`; it never stores the article, because the feed does not carry it either.

## Why the API is not used, and why the snapshot is authoritative

The GraphQL endpoint (`/api/graphql`) answers `403 Forbidden - Invalid origin` to any client outside their own
domains. The allowlist is deliberate — `site/gatsby-site/server/requestOrigin.ts` compares `Origin` against
`{https://incidentdatabase.ai, https://staging-aiid.netlify.app}`. Sending a forged `Origin` would be
circumventing an access control, so this collector does not call the API at all.

Instead it reads the **weekly point-in-time dumps** linked from
<https://incidentdatabase.ai/research/snapshots/>: full database, MongoDB archive / JSON / CSV, public bucket,
currently ~166 MB. A dated dump beats a scrape on every axis that matters: complete, reproducible, and citable
by snapshot id.

Measured on the snapshot of **2026-12-07** (`backup-20261207100658.tar.bz2`, 166,185,273 bytes,
sha256 `050dfebdd1a3c809…`, downloaded in 4.6 s):

| collection | documents |
|---|---|
| incidents | 1,869 |
| reports | 7,583 |
| classifications | 2,990 |
| entities | 7,894 |

Ingest of the whole snapshot takes ~3 s and produces 9,452 records (~87 MB JSONL).

## Usage

```bash
# 1. download by hand from the snapshots page, then
tar -xjf backup-20261207100658.tar.bz2

# 2. ingest (no network)
python scripts/aiid_snapshot_ingest.py \
  --snapshot-dir ~/data/aiid-snapshots/mongodump_full_snapshot \
  --snapshot-id 20261207100658 \
  --out data/aiid/20261207100658
```

`--include-text` stores each publisher's article; **off by default**, see below. `--limit` and `--kinds`
(`incident,report`) make a smoke run possible.

## The text-licence decision

Report text belongs to the publisher — the Guardian, the New York Times, a security vendor's blog — not to the
Responsible AI Collaborative and not to us. Storing it is a per-publisher decision that a collector should not
make silently. So the default is metadata only: report number, url, domain, title, description, date, language,
authors, incident membership. When `--include-text` is used, the record carries
`text_licence: publisher` and `text_completeness: full_text`.

The same decision holds inside the raw payload: with text off, `plain_text` is stripped from what is stored, so
a "metadata-only" record cannot contain the article in a field nobody looks at. Vector embeddings are dropped
in both modes — they are model output, not source data, and they dominate the size.

## What the data looks like

From the 2026-12-07 snapshot:

- **Languages**: en 9,008; es 108; de 46; it 35; fr 34. Overwhelmingly English — a Finnish or Swedish AI-harm
  discourse is essentially absent, which is a finding in itself and a gap for the FI27 arena rather than
  something to paper over.
- **Top report domains**: theguardian.com 245, nytimes.com 237, washingtonpost.com 191, reuters.com 171,
  theverge.com 129, bbc.com 107 — the elite-media stratum, not grassroots.
- **Incident dates**: 1983 → 2026, with 2025 (479) and 2026 (351) dominating; the database is growing fast.

## The source's own model (what to map, and what not to)

Neither interface publishes an ontology. There is no RDF, no shared vocabulary for a "speech" or a "report":
the model is the field list, and it has to be read rather than looked up.

**RSS 2.0, item = report.** The feed declares `dc`, `content` and `atom` namespaces but its items use plain RSS
elements. In the 2026-12-09 fetch, all 100 items carried exactly `title`, `description`, `link`, `guid`,
`pubDate` and `enclosure`:

| Element | Whose words, whose identifier |
|---|---|
| `title` | the **publisher's** headline |
| `link` | the **publisher's** article — the only thing a reader can check, so it is the record's identity |
| `guid` (`isPermaLink="false"`) | the **report's UUID**, an AIID identifier that is neither the report number nor the incident number |
| `pubDate` | the report's publication day, not the day it was added to the database |
| `description` | the **AIID editor's note** about the report — sometimes empty, sometimes a safety note about what was withheld. In 98 of 100 items it ends with `(https://incidentdatabase.ai/cite/<incident_id>#<report_id>)`, which is the **only** place the numeric ids appear |
| `enclosure` | a fallback illustration image, not part of the report |

So the feed is report-level and the incident is reachable only through that citation link —
`citation_ids()` extracts it, and a record with neither guid, link nor citation is skipped rather than given
an invented identity.

**The snapshot is a Mongo archive with three collections that matter here**: `incidents` (editor summary +
`reports` membership array), `reports` (`report_number`, `url`, `title`, `authors`, `date_published`, optional
`plain_text`), `classifications`, plus `entities`. The incident's `Alleged deployer of AI system`,
`Alleged developer…` and `Alleged harmed…` fields are allegations by whoever filed the report; the collector
marks them `attribution_status: alleged`.

**Classifications are third-party vocabularies, not AIID's own.** The `taxonomies` page lists the schemes the
database applies: **CSETv1** (harm distribution basis; sector of deployment; *Goals, Methods and Failures* —
known AI goal, known AI technology, known AI technical failure) and the **MIT AI Risk Repository** (a causal
taxonomy of entity / intent / timing plus a 23-domain taxonomy), with `Risk Domain`, `Entity`, `Timing` and
`Intent` as attributes. Each scheme is contributed by its authors, so a classification is **a classifier's
claim about an event**, not a property of the event — the same epistemic status the incident's editor
summary already carries, and the reason the source note treats an AIID count as a count of the database.

## Limits, stated

- **Not a sample of anything.** It is a curated, English-language, editor-mediated record of *reported* harms.
  Absence from the AIID is not absence of harm.
- **The grouping is editorial.** Which reports belong to one incident is an AIID decision, not a fact; the
  `reports` array is preserved so the grouping can be re-examined.
- **Allegations stay allegations.** No field here is a finding of liability, causation or intent.
- **Not registered in the scheduled collector.** Both a feed collector and a snapshot ingest exist and have
  been run; neither is wired into cron. Until that registration happens, the honest description is
  "collection exists and has been run", not "collecting".

LaclauGPT
