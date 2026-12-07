# AI26 TikTok multimodal pilot (#568)

This is a **bounded exception** to the normal AI26 text-only profile (#450). It is
opt-in, researcher-operated and only for the TikTok video pilot. The normal AI26
Laskin text collection and analysis schedule stays unchanged.

## What is implemented

- The existing Firefox extension already intercepts public TikTok API responses
  and, when the backend advertises `capture_media_inline: true`, forwards
  browser-authorized TikTok video bytes to `/media-capture` unchanged.
- The AI26 browser backend can now run in pilot mode. It enables inline media,
  keeps canonical metadata in MongoDB, uploads the video immediately to private
  CSC Allas through the existing S3 adapter, and verifies the uploaded size plus
  the SHA-256 metadata when the object store returns it.
- The canonical collection id is `ai26_tiktok_multimodal_test`. The handoff
  contract requires a verified video for this collection; a caption alone is not
  enough to make a record analysis-ready.
- A durable `ai26__media` MongoDB collection keeps pending/verified/failed state.
  A video and its metadata response can arrive in either order: the row is
  linked by URL, and a video that arrives after the row updates that row
  immediately.
- `scripts/run_ai26_tiktok_media.sh` is the one-minute recovery worker (cron
  wrapper). It is deliberately separate from the normal AI26 media wrapper,
  which remains a text-only no-op.

## Not claimed by this increment

- No live TikTok, Allas or Roihu smoke was run from this checkout. CI is offline
  by design and the collection workstation is researcher-operated.
- The one-minute cron entry is **not installed** by this change. The operator
  must install it on the collection host and verify it there.
- Roihu-only analysis is a companion #650 contract; this repository emits the
  media state and handoff, but does not run Analysis workers.
- Candidate accounts were not registered as verified live profiles. The exact
  public URLs and caps belong in the operator's private study config; this
  public document records the policy, not a claim that every profile exists.

## Required runtime configuration

The pilot requires all of the following, in the private runtime env:

```text
LACLAUGPT_AI26_TIKTOK_PILOT=1
LACLAUGPT_PROJECT_ID=ai26
LACLAUGPT_AI26_COLLECTION_ID=ai26_tiktok_multimodal_test
LACLAUGPT_RECORD_BACKEND=mongodb
LACLAUGPT_OBJECT_BACKEND=s3
LACLAUGPT_MONGODB_URI=<private>
LACLAUGPT_MONGODB_DATABASE=<private>
LACLAUGPT_S3_BUCKET=<private AI26 bucket>
LACLAUGPT_S3_ENDPOINT_URL=https://a3s.fi
LACLAUGPT_S3_PREFIX_ROOT=projects
LACLAUGPT_CAPTURE_MEDIA_INLINE=true
LACLAUGPT_CAPTURE_MEDIA_MAX_BYTES=67108864
```

Without the pilot flag, `Settings.ai26_text_only` remains true and the backend
does not enable media or Allas. Do not copy this block into the normal Laskin
profile.

## Researcher-operated capture

1. Use the AI26 Firefox profile and load the unpacked `browser/firefox` add-on
   through `about:debugging` → **Load Temporary Add-on**, then **Reload** after
   extension changes.
2. Start the AI26 backend with the pilot env. The existing operator wrapper is
   `scripts/start_ai26_x_capture.sh`; its name is historical, the backend is the
   shared capture server.
3. Confirm `/status` reports `study: ai26`, `ai26_tiktok_pilot: true`,
   `media_capture_backend: s3` and a non-zero `capture_media_max_bytes`.
4. Open one public target and play/scroll the video so TikTok requests the video
   bytes. The extension captures only the configured platform endpoints and
   TikTok video responses; it does not capture credentials, cookies or pages
   outside those hosts.
5. Check `stats.media_captures`, `stats.media_linked`, and the `ai26__media`
   status counts. A verified media object must have a `s3://` reference and a
   SHA-256 before the record can leave `waiting_media`.

The supplied research targets are:

- `https://www.tiktok.com/@distilled_ai`
- `https://www.tiktok.com/@mauton1`
- `https://www.tiktok.com/@aiagentti`
- `https://www.tiktok.com/search?q=teko%C3%A4ly`
- `https://www.tiktok.com/tag/teko%C3%A4ly`

Candidates requiring live verification: `@tekoalyolli`, `@minishagoel_ai`,
`@mattrwolfe`, `@liamottley`. Search/tag discovery should add at least two more
Finnish AI-focused public accounts. Record the exact URLs, date, surface and
observed language in the private source inventory. Suggested pilot caps: 5–10
videos per surface, 30–50 unique videos overall. This is a technical sample, not
a probability sample, and accounts must not be assigned ideological labels.

## Cron recovery

The immediate upload happens in the `/media-capture` request; cron is recovery,
not the normal ingestion delay. On the collection host, after the pilot env is
present:

```bash
# inspect first; do not install an unverified schedule blindly
bash scripts/run_ai26_tiktok_media.sh
# install a one-minute entry using the host's normal cron/launcher convention
# * * * * * cd <checkout> && LACLAUGPT_ENV_FILE=<private-env> \
#   LACLAUGPT_STUDY_CONFIG=<private-study> bash scripts/run_ai26_tiktok_media.sh
```

The wrapper uses `flock`, a bounded batch (`LACLAUGPT_TIKTOK_MEDIA_BATCH_LIMIT`,
default 10), and the existing distributed media runner. It must run only on the
collection host with the pilot env. Capture-to-download and download-to-upload
timestamps are visible through the extension/backend logs and `ai26__media`
`created_at`/`updated_at` fields; the worker does not invent an upload time for a
pending object.

## Failure states

- `pending`: metadata reference exists, bytes not yet verified.
- `verified`: Allas upload returned and its size/checksum metadata matched.
- `failed`: upload or recovery failed; bounded retries may retry.
- `access_restricted`: existing media rules for a session-bound URL; never bypass
  access controls or replay cookies.
- A refused upload persists a failed media state and keeps the canonical record
  out of analysis; it does not fall back to caption-only analysis or Laskin.

## Verification in this repository

```bash
python3 -m pytest tests/test_issue568_ai26_tiktok_pilot.py \
  tests/test_issue_188_tiktok_session_media.py \
  tests/test_capture_pipeline.py -q
ruff check src/laclaugpt_data_collection tests/test_issue568_ai26_tiktok_pilot.py
```

The tests use synthetic payloads and fake object stores only. Live acceptance
requires the researcher Firefox session, private MongoDB/Allas credentials, the
collection host cron install and the Roihu handoff from #650.

## Bounded Stage 1 smoke launcher (#178)

`scripts/start_ai26_tiktok_test.sh` starts the same Firefox capture backend in
pilot mode for a manual, bounded Stage 1 smoke test. It reuses the private FI27
runtime env for MongoDB/Allas credentials and writes them only to a 0600
temporary env; it never prints secrets. The Firefox add-on defaults to
`127.0.0.1:8765`, so stop `ai26-capture.service` first and restore it after the
manual capture. The matching stepwise runbook is
`LaclauGPT-Data-Analysis/docs/AI26_TIKTOK_GWEN_SMOKE_TEST.md`.
