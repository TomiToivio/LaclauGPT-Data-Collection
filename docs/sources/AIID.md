# AI Incident Database (AIID) — collection

Source: [incidentdatabase.ai](https://incidentdatabase.ai/), the AI Incident Database maintained by the
Responsible AI Collaborative.

Collector: `src/laclaugpt_data_collection/collectors/aiid.py`
Ingest script: `scripts/aiid_snapshot_ingest.py`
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

## Access: snapshots, not the API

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

## Limits, stated

- **Not a sample of anything.** It is a curated, English-language, editor-mediated record of *reported* harms.
  Absence from the AIID is not absence of harm.
- **The grouping is editorial.** Which reports belong to one incident is an AIID decision, not a fact; the
  `reports` array is preserved so the grouping can be re-examined.
- **Allegations stay allegations.** No field here is a finding of liability, causation or intent.
- **Not registered in the scheduled collector.** This is an offline snapshot ingest. Wiring it into a cron
  collector is a separate step, and until that is done the honest description is "ingest exists and has been
  run", not "collecting".

LaclauGPT
