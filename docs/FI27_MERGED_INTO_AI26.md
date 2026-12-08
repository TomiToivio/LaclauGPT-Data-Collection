# FI27 merged into AI26 (2026-12-08)

FI27 retires as a study. AI26 is the single active study and gains FI27's Finnish
parliamentary arena; nothing was deleted, relabelled silently or rewritten in place.
This note records what moved, how it can be undone, and what is still open.

Refs: #651 (merge), #642 (submit route), #629 (standing daily task), #602 (Finnish
stratum), #614 (continuous collection).

## 1. Records

Both collections live in the same MongoDB database.

| | records |
| --- | --- |
| `fi27__records` before | 728 |
| `fi27__records` after | **728** (untouched) |
| `ai26__records` before | 25,649 |
| copied into AI26 | **703** |
| skipped because the URL already existed in AI26 | 25 |
| `ai26__records` after | 26,363 (703 merge + 11 from the live cycle) |

Every copied document carries:

```json
"merge": {
  "target_study": "ai26",
  "source_study": "fi27",
  "source_collection": "fi27__records",
  "source_document_id": "<original _id>",
  "merged_at": "2026-12-08T00:43:00+00:00",
  "run_id": "merge-fi27-into-ai26-20261208T004300Z",
  "tool": "merge-study-records/1"
}
```

plus `source.raw_metadata.legacy_project_id` / `legacy_collection_id`, and an appended
`provenance` entry (`stage: "merge"`). Sampling dates, language, arena, raw capture and
source-native ids are preserved as they were.

Backup taken before the write: `~/backups/mongo/fi27__records-20261208T003723Z.jsonl.gz`
(647 documents at that moment; the source kept growing until the timers were stopped).

**Rollback:** `db.ai26__records.deleteMany({"merge.run_id": "merge-fi27-into-ai26-20261208T004300Z"})`.
The source collection was never modified, so the merge can be redone from scratch.

**Idempotency proof:** a second dry run after the write reported
`insert: 0, skip_already_merged: 703, skip_url_present: 25`.

### Misrouted records found during the audit (#642)

`fi27__records` contained **2 documents stamped `collection_id: ai26`** — the
`digital-strategy.ec.europa.eu` and `ai.gov.gr` URLs from the #642 report, written by a
statement backfill with `project_id: fi27` and `collection_id: ai26`. They are now
copied to AI26 with both original ids preserved in `merge` and
`source.raw_metadata.legacy_collection_id`. They were **not** deleted from FI27, and no
record was rewritten in place: #642's acceptance forbids a historical migration, so
the audit is the deliverable and this merge is a copy.

## 2. Configuration

- `ai26.private.yaml` gains two groups, `arena: parliamentary`, `legacy_study: fi27`:
  - `ai26_parliamentary_institutions` — President, Government, Parliament (X, Instagram)
  - `ai26_parliamentary_parties` — registered parties, one row per party (X, Instagram, TikTok)
- Instagram and TikTok are now enabled for AI26 with the merged roster; previously both
  were disabled. Capture of these platforms is therefore a **new** AI26 stratum.
- The Laskin manifest `data/config/ai26.sources.toml` gained the 12 FI27 feed rows
  verbatim, each with `legacy_study = "fi27"` and `legacy_source_id`. Disabled rows stay
  disabled with their measured rationale, so the recorded gaps remain visible.
  Manifest now holds 79 feed rows (12 legacy FI27), no duplicate names; the live cycle
  after the change collected 11 new records and reported the drift as an escalation.

## 3. Host state

- `fi27-capture.service`, `fi27-browser.service` and both FI27 timers are **stopped and
  disabled**; the merged sources are collected by AI26's manifest and the AI26 browser.
- `/tour` on the AI26 backend (port 8765) now returns the merged parliamentary accounts
  across X, Instagram and TikTok — verified after `systemctl --user restart ai26-capture`.


## 3b. Eduskunta cycle retargeted (same day)

The six-hourly parliamentary collector was still scheduled as `fi27-eduskunta.timer`, which
would have kept writing FI27 records after the merge. It now exists as
`ai26-eduskunta.timer` → `ai26-eduskunta.service`:

- the study, storage and study config are AI26's (`data/config/ai26-localhost.env`);
- the search terms still come from the merged FI27 codebook, which is only a keyword index;
- `LACLAUGPT_FI27_COLLECTION_ID=ai26` overrides the script's `fi27` default.

First test run wrote 52 plenary speeches into `ai26__records` but stamped
`collection_id: fi27` (the script default applied before the override). Those 52 were
corrected to `collection_id: ai26`; no other field changed and none were deleted. A second
run inserted 0 new documents (all duplicates of the same rotation slot). `fi27-eduskunta.timer`
is stopped and disabled; `ai26-eduskunta.timer` is active with the next fire at 06:20 EET.

## 4. What is still open

- **All-party expansion plan** and the **Vasemmistoliitto pilot inventory**: the official
  2027 candidate gallery still has to be reconciled account by account (published
  website, verified TikTok/Instagram, constituency, official listing URL, verification
  date), tracking missing links instead of guessing handles.
- **Manifesto ingestion** (party programmes with dated version, language, document type)
  and **Eduskunta API** incremental collection are not implemented in this merge.
- **One canonical codebook** across Collection, Analysis and Visualization is a
  cross-repository change and was not attempted here.
- **Private dashboard codebook editor** belongs to Visualization.
- The two misrouted records should be re-submitted through the corrected `submit` path
  if they are needed as *submitted* sources; the existing copies are backfill records.
