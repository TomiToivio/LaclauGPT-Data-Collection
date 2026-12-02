# Starting the pilot, in the order that works

Collection is bounded to 50 videos by `tiktok.toml`, and the first thing that can stop it is not code.

## 1. The capture needs a logged-in Firefox

Measured on NooPunk, 2026-12-02, logged out, three user agents (desktop Firefox, iPhone Safari, Android Chrome):

```
https://www.tiktok.com/@tekoalyolli     378 KB, webapp.user-detail present, videoCount 162, itemList []
https://www.tiktok.com/@distilled_ai    379 KB, videoCount 18,  itemList [], 0 anchors matching /video/
```

The account metadata is served; the videos are not. Running `ingest` on such a capture now says so in one word:

```json
{"parsed": 0, "reason": "session_required", "video_count": 162}
```

So: open Firefox **on this host**, log in to TikTok once, and capture a profile page with the extension in
`browser/firefox/` (or save the page's HTML / the `api/post/item_list` JSON). The session is the researcher's; it is
never written to the repository, to a log, or to `source_json`.

## 2. Ingest the capture

```bash
cd ~/repos/LaclauGPT-Data-Collection
set -a; . data/config/ai26-localhost.env; set +a

.venv/bin/python -m collection.tiktok.ingest \
  --capture ~/captures/tekoalyolli.html \
  --surface https://www.tiktok.com/@tekoalyolli \
  --no-upload          # drop this once Allas keys exist
```

`--no-upload` parses, stores and leaves `source_downloaded=false` with the reason recorded: nothing pretends to be
archived. Without it, the download happens immediately and the upload is verified before the flag is set.

## 3. Hand off to analysis

```bash
.venv/bin/python -m collection.tiktok.cron.handoff --limit 20
```

Copies `source_downloaded=true, source_processing=false` records into `laclaugpt_data_analysis` in the same
database, then flags the source record. Safe to re-run: the second run copies nothing.

## 4. Then Data-Analysis reads them

```bash
cd ~/repos/LaclauGPT-Data-Analysis
make api    # confirms the model endpoint answers before the run
```

## What is still missing, and is not a code problem

- **Allas**: no `LACLAUGPT_S3_BUCKET`/keys on this host, so `source_downloaded` cannot legitimately become true for
  real media. Set them in the ignored env file; the download path already verifies size and SHA-256 on read-back.
- **A logged-in session**: see step 1.
