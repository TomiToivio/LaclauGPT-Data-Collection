# AI26 TikTok media pilot: capture → download → Allas, without waiting for cron (#568)

This is the code side of the TikTok multimodal pilot. It changes nothing about normal AI26
collection: the Laskin text-only pipeline keeps its 24/7 schedule, and both flags below default to
**off**.

## Why a separate path exists

TikTok serves video from a signed, short-lived `downloadAddr`. A cron runner that wakes on the next
tick can find nothing but a 403 by the time it gets there. The pilot therefore downloads at capture
time, while the URL the browser saw is still valid, and treats cron as **recovery** — the thing that
retries what failed, not the thing that starts the work.

## The two switches

| setting | env | default | what it does |
|---|---|---|---|
| `capture_media_inline` | `LACLAUGPT_CAPTURE_MEDIA_INLINE=1` | off | lets the Firefox extension hand video bytes to the loopback server (`/media-capture`) |
| `capture_media_immediate` | `LACLAUGPT_CAPTURE_MEDIA_IMMEDIATE=1` | off | starts a bounded download as soon as a record with media references is captured |

`capture_media_immediate` is ignored unless `capture_media_inline` is also on: the handoff has to
exist before there is anything to download.

## What happens to one TikTok post

1. The extension sees a TikTok API response and posts the body to the loopback server; a video the
   browser streams is posted to `/media-capture` as bytes.
2. The server writes the canonical record and registers its `media_references`.
3. If the immediate path is on, each new reference is submitted to a **bounded queue** (16 waiting
   jobs, one worker). The submission never blocks the capture path.
4. The worker downloads the file, validates that the bytes are a playable video, stores them with a
   SHA-256 and marks the media row. Verified objects are what downstream analysis may use.
5. If the queue is full, the job is **dropped and counted** rather than queued indefinitely, and the
   key is forgotten so a later capture can try again. `scripts/run_ai26_laskin_media.sh` picks up
   anything left pending on its next run, with the store's own attempt accounting.

A repeated capture of the same post — a scroll back, a second surface, a reload — is de-duplicated
by media key, so one post is downloaded once.

## Recovery

`scripts/run_ai26_laskin_media.sh` already drives `laclaugpt_data_collection.distributed_media_runner`
(upload to the configured S3/Allas bucket, `--lock` to prevent overlapping runs). For the pilot it is
run at a one-minute cadence; the immediate path is what makes that cadence a safety net rather than
the ingestion delay.

## What the counters say

The capture server's `/status` reports `media_captures`, `media_linked`, `media_rejected` and
`media_immediate_submitted`. The queue itself exposes:

| counter | meaning |
|---|---|
| `submitted` | jobs accepted for immediate download |
| `skipped_duplicate` | repeated capture of a post already being handled, or already terminal |
| `dropped_capacity` | queue was full; the job stays pending for the cron runner |
| `completed` | bytes stored and the media row marked |
| `failed` / `failures` | download did not complete, with the reason (typically an expired URL or a 403) |

A `failed` count is not automatically a defect: an expired signed URL is the expected failure mode,
and it is exactly what the cron retry exists for.

## What is not in this increment

- Embedded TikTok state (`SIGI_STATE`, `__UNIVERSAL_DATA_FOR_REHYDRATION__`) parsing. The extension
  already captures the API endpoints listed in the issue; HTML-embedded state is a separate parser
  and a separate fixture set.
- The registered test accounts and search/hashtag surfaces. Those need a researcher-operated Firefox
  session, so they are a live step, not a code step.
- Roihu-only routing. That is the Analysis side (#650); this path produces verified objects and
  leaves them where that gate expects them.
