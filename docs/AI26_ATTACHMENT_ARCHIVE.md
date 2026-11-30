# AI26 attachment archive (#383)

Collect attachments now; do not understand them. Every record this pipeline writes carries
`analysis_state: "not_analysed"`, so no downstream step can mistake an archived file for an analysed one.
Frame extraction, OCR, transcription and vision are not implemented here and are not triggered by anything
in this package.

## What is collected

Attached files only, per platform:

| platform | what is taken | what is deliberately not taken |
| --- | --- | --- |
| X | `extended_entities.media` photos, the **highest-bitrate mp4 variant** of a video, GIFs | `card.image` (a link-preview crop), `.m3u8` playlists (unplayable offline) |
| Bluesky | `embed.images[].fullsize`, `embed.video`, an explicitly attached PDF in `embed.external` | `external.thumb` (a preview of a page) |
| Mastodon | `media_attachments[].url` | `preview_url` (a resized derivative) |

A link preview is not an attachment: archiving thumbnails would fill the bucket with crops of other
people's homepages and would turn link enrichment into multimodal collection, which the issue keeps out of
scope.

## Storage

Content-addressed, path-safe keys — the checksum decides the name, never a server-supplied filename:

```
<prefix>/<project>/<sha256[:2]>/<sha256>.<ext>
e.g. Multimodal/ai26/5e/5e66e0…9419.mp4
```

Two posts embedding the same image store **one object and two attachment records**, each naming its own
source item, so every source-to-attachment relation survives deduplication.

Uploads go through the existing `S3ObjectStore`, which already pins the botocore checksum settings the CSC
Allas gateway requires and already verifies the landed size by reading the object back. A record becomes
`verified` only after that read-back; `put_object` returning is treated as a promise, not a fact.

> The store is constructed with `prefix=""` and the archiver owns the key layout. Setting both silently
> uploads to `Multimodal/…/Multimodal/…`, which is exactly what the first smoke run did — the object was
> verified under the doubled key and the cleanup then 404'd. One owner per key.

## Record shape

```json
{
  "project_id": "ai26",
  "source": {"item_id": "x:1", "url": "https://…", "platform": "x", "author": "@someone"},
  "attachment": {"id": "media:11", "url": "https://…", "mime": "image/png", "size": 74, "sha256": "a9de…"},
  "storage": {"key": "Multimodal/ai26/a9/a9de….png", "uri": "s3://…/Multimodal/ai26/a9/a9de….png",
              "state": "verified"},
  "collected_at": "2026-11-30T17:14:52+00:00",
  "attempts": 2,
  "last_error": "http_error",
  "deduplicated": true,
  "analysis_state": "not_analysed"
}
```

`attempts` and `last_error` are kept after a successful retry: an operator needs to see that a CDN failed
once, not a record that looks like it always worked.

## States and failures

| state | meaning |
| --- | --- |
| `verified` | stored and size-checked by read-back |
| `failed` | refused or exhausted retries — carries `last_error` (`too_large`, `unsupported_type`, `not_found`, `http_error`, …) |
| `refused` | the URL was not https (or not an opt-in loopback fixture) |

Retries are bounded (default 2, backoff 2 s/4 s/8 s). A 404 and a wrong content type are **not** retried:
they will not become true. Failures never propagate into the text collector — `archive()` returns a record
and `archive_many()` isolates one bad item from the rest of the batch.

Safety rails: https only, declared size checked before download, body size checked during it, magic-byte
type detection (the server's `Content-Type` is a hint from an untrusted party), executables rejected, temp
files removed after the attempt, nothing executed.

## Host steps

1. **Any collector host** — set the Allas endpoint/bucket/prefix through `LACLAUGPT_ALLAS_ENDPOINT`,
   `LACLAUGPT_ALLAS_BUCKET` and `--prefix`; credentials come from the host's own AWS profile, never from a
   repository file. Verify with the smoke command below before enabling it on a live collector.
2. **Run the smoke** — `python scripts/archive_ai26_attachments.py --prefix Multimodal/smoke smoke`
   generates a PNG, a PDF and (if the host has an encoder, otherwise a published test clip) an MP4, serves
   them on loopback, archives them through the real store, prints `OK`/`FAIL` per type, then deletes them.
3. **A collector** — call `attachments_for(platform, payload)` on each captured post, pass the results to
   `AttachmentArchiver.archive_many()`, and store the returned documents beside the post record. Text
   collection must not await this call.
4. **Laskin** — the pipeline above is what ran here; the same three commands apply.

## Evidence (2026-11-30, AI26 bucket)

```
OK  image/png        state=verified  bytes=     74 sha256=a9de3e85eeb2
OK  application/pdf  state=verified  bytes=    193 sha256=ab0e8a473708
OK  video/mp4        state=verified  bytes= 574823 sha256=5e66e01296a4
removed all three after verification
```

26 offline tests cover extraction, deduplication, size limits, type refusals, retry/backoff, batch
isolation, key safety and the adapter.

## Not implemented

- Wiring `attachments_for` into each collector's capture loop (needs each collector's payload shape version;
  the extraction layer is ready and tested).
- Any multimodal processing, and any job that would enqueue archived files for analysis.
- Dashboard surfacing of attachment metadata.
- EP24: untouched by construction — the bucket, prefix and project id are explicit arguments.

## Canonical Mongo worker (production integration)

The opt-in worker from #530 reads the existing AI26 canonical records, including
inline native X, Bluesky and Mastodon captures. It does not require capture loops
to wait for attachment downloads or to write new media references into the text
handoff. The worker also considers existing explicit media/file references and
direct PDF URLs. No schema version change is needed: attachment status is an
additive entry in the existing private `source.raw_metadata` map.

On each authorized collector host, using the existing AI26-only Mongo/Allas
configuration, configure the exact approved HTTPS CDN and document hosts, then run:

```bash
export LACLAUGPT_AI26_ATTACHMENT_ARCHIVE=1
export LACLAUGPT_AI26_ATTACHMENT_HOSTS='<approved comma-separated hostnames>'
python -m laclaugpt_data_collection.ai26_attachment_archive --limit 25
```

The worker defaults to disabled. It verifies uploaded bytes by SHA-256 readback,
stores state `archived` with `analysis_state: not_analysed` and never creates
analysis jobs. Unlike the standalone smoke utility, its object layout is the
existing distributed namespace's `media/attachments/<sha256>` layout.
Do not run both implementations as production workers. Run only one canonical
worker at a time until cross-host leasing is validated on authorized hosts. Host smoke validation
and public snapshot exclusion must be confirmed before enabling scheduled runs.

### #539 deployment safety gate

The canonical worker now requires the shared, project-scoped Redis service.
Each attachment URL and each content digest receives an atomic, expiring lease
with a unique owner token. Workers re-read the latest record after claiming,
renew before upload and persistence, and cannot release another worker's lease.
An expired worker leaves pending attachments eligible for a later scan. Allas
conditional creation (`If-None-Match: *`) prevents overwriting an object even if
a worker lost its lease during upload. Existing objects must pass both SHA-256
metadata and byte readback verification; older objects lacking metadata require
operator remediation rather than an unconditional overwrite.

On an authorized collector only, with its established private Mongo, Redis,
Allas and approved CDN settings, select an existing unarchived attachment and run:

```bash
LACLAUGPT_AI26_ATTACHMENT_ARCHIVE=1 python -m laclaugpt_data_collection.ai26_attachment_archive \
  --smoke-source "$SOURCE_URL" --smoke-attachment "$ATTACHMENT_URL"
```

Expected output: one archived, zero failed, zero skipped. The worker verifies
the S3 HEAD `x-amz-meta-sha256` and SHA-256 of GET bytes; inspect the private
record to confirm `analysis_state: not_analysed`, unchanged handoff and no new
analysis job. Do not put the URLs, credentials or raw record in issue comments.
Run the same fixture concurrently from both authorized hosts, then repeat
after an interrupted worker's lease expires. Record only counts and pass/fail.
The export/snapshot exclusion test is maintained in Data-Visualization's
`tests/test_issue366_export_security.py`. A synthetic test is not proof of live
deployment. Keep the schedule disabled until the deployed exporter, two-host
run and real attachment smoke all pass, including Allas conditional PUT support.
