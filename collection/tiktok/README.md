# TikTok collector v2 (#581)

An isolated, simplified collection path for the AI26 multimodal pilot. It exists beside the existing
collectors and shares nothing with them at runtime: one settings file, one collection, one frozen
schema, immediate media archiving. Nothing here modifies or migrates the legacy pipeline.

## The frozen record

Every document has exactly these sixteen top-level keys — no more, no fewer, for every source:

```
source_url  source_id  source_text  source_type  source_title  source_author
source_published  source_json  source_file  source_downloaded  source_allas
source_insert  source_update  source_project  source_reason  source_processing
```

Everything platform-specific lives in `source_json`: metrics, hashtags, music, the discovery surface,
the capture timestamp, the last media error. `schema.py` refuses an extra root field by name, and the
tests pin the tuple, so adding a seventeenth field is a deliberate act with a failing test in front of
it — not something that slips in with a collector.

Two state invariants are enforced rather than documented:

- `source_downloaded` is true only when there is no media, or when a verified Allas object exists
  (`source_allas` non-null). A record cannot claim an archive it does not have;
- `source_insert` never changes, and a re-discovery cannot reset `source_downloaded` or
  `source_processing` — those belong to the code that performs the step.

## Files

| file | what It does |
| --- | --- |
| `schema.py` | the sixteen-field contract and its validator |
| `database.py` | one collection, unique `source_url` index, atomic upsert, state setters |
| `scraper.py` | maps the existing TikTok parser's output onto the sixteen fields |
| `download.py` | immediate download, playable-container check, verified Allas upload |
| `ingest.py` | one captured payload in: parse, upsert, download, archive |
| `handoff.py` | copy to analysis, then flag — safe to re-run after a crash |
| `cron/media_recovery.py` | one-minute recovery for expired URLs and failed uploads |
| `cron/handoff.py` | one-minute collection → analysis transfer |
| `tiktok.toml` | disabled settings template |

## Running it on NooPunk

```bash
# the environment file (not in git) supplies LACLAUGPT_MONGODB_URI and, for Allas, LACLAUGPT_S3_*
python -m collection.tiktok.ingest --capture page.html --surface https://www.tiktok.com/@distilled_ai --config data/config/tiktok-v2.toml

# recovery and handoff, every minute, each with its own lock
flock -n /tmp/tiktok-media.lock   python -m collection.tiktok.cron.media_recovery --limit 10 --config data/config/tiktok-v2.toml
flock -n /tmp/tiktok-handoff.lock python -m collection.tiktok.cron.handoff --limit 25 --config data/config/tiktok-v2.toml
```

A missing `LACLAUGPT_S3_BUCKET` makes the uploader raise rather than write somewhere unexpected, and
`--no-upload` exists so a parse-only run cannot be mistaken for an archived one. The settings file is
honoured before any network work: `download = false` stores records without fetching media, and
`upload_to_allas = false` leaves media pending with an explicit upload-disabled reason instead of
constructing a real uploader. The recovery cron also respects all three enable/download/upload switches;
it never fetches other source types. If an upload fails after the local download, the complete staged
file is reused on the next attempt, even if the original signed URL has expired.

## What is verified, and what is not

Verified in this branch: the schema contract and its refusals, upsert idempotency and project merge,
media gating (`source_downloaded` cannot be set without a verified reference), the handoff's
copy-then-flag ordering, and the scraper's mapping of real TikTok item structure (including the profile
`itemList` shape that #568 fixed). All 29 tests run offline against `mongomock` and fake fetchers.

Not verified here, and deliberately not claimed:

- **No Allas object has been written from this code.** The bucket and keys are not on this host, so the
  upload path is exercised with a fake uploader that verifies what it stores; the real `AllasUploader`
  has not run.
- **No live TikTok capture has been ingested.** Capture is the researcher's Firefox session; this
  branch has not been pointed at a live page.
- Media validation is a container-signature check, not a decode. Proving a video is playable belongs to
  the analysis side, and pretending otherwise here would move a lie downstream.

## Firefox capture bridge

On NooPunk only, copy the disabled template to an ignored local configuration, set
the pilot database and authorized surfaces, and explicitly enable it. Supply
local authenticated `LACLAUGPT_MONGODB_URI`, `REDIS_URL`, private Allas credentials
and a random 32-character-or-longer `TIKTOK_CAPTURE_TOKEN` in the environment.
Run:

    python -m collection.tiktok.firefox_server --config data/config/tiktok-v2.toml

Temporarily load `firefox/manifest.json` in Firefox via about:debugging, then enter
the capture token in its popup and enable capture. The bridge listens on loopback,
checks the authorized tab and uses the same ingest and schema as saved captures.
No live testing on other hosts is authorized. Redis and MongoDB must respond locally.
