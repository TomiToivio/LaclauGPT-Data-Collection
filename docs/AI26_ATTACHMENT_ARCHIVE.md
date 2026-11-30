# AI26 attachment archive (Visualization #383)

Collect and store only. The existing media runner, inline media capture, raw
Allas upload, OCR, transcription, PDF extraction and vision analysis remain
disabled. This worker reads canonical Mongo records and attaches private
operational metadata, without invoking normal collection upsert, recomputing
handoff or enqueuing analysis. Existing text collection remains independent
of Allas availability.

## Localhost and Laskin (opt-in, separate scheduled process)

Install the existing distributed extra. Use the authorized private profile
on each machine, with AI26-only Mongo and Allas credentials/ACLs. Supply
the real config and secrets privately; never put them in Git or stdout.
Set the following private runtime variables:

- LACLAUGPT_PROJECT_ID=ai26
- LACLAUGPT_AI26_ATTACHMENT_ARCHIVE=1
- LACLAUGPT_AI26_ATTACHMENT_HOSTS (comma-separated exact approved source/CDN hosts)

Use the existing Mongo and S3 environment variables; the archive requires
the canonical AI26 records collection and an HTTPS Allas endpoint.
After loading the private profile, run:

```sh
python -m laclaugpt_data_collection.ai26_attachment_archive --limit 25
```

Schedule independently of the text worker. Use a separate lock on each host
(e.g. flock) to avoid overlapping cycles. The same invocation works on the
local Linux/WSL hosts and Laskin. Disable by unsetting the archive flag;
the previous media runners must remain disabled.

Only canonical media/file reference URLs and direct PDF links in preserved
external URLs are considered. Redirects require the same exact host allowlist,
public DNS addresses, HTTPS and a bounded read. Public, accessible PDFs,
JPEG/PNG/GIF/WebP and MP4/WebM are recognized using file signatures. Other
formats and access-restricted sources fail without bypass. Downloads are
bounded in memory (64 MiB per file) and never executed or decoded as research
content. Successfully stored objects use the existing AI26 media prefix and
content SHA-256, with size and read-back checksum verification. No arbitrary
filenames are used. Identical bytes share a storage key; every source retains
its own attachment relation. Failed attempts record only exception category,
retry time and attempt count; three attempts maximum.

The per-source private archive map lives in
source.raw_metadata.ai26_attachment_archive, keyed by URL digest. It carries
the source URL, timestamp, MIME, size, checksum, object reference, status and
deferred analysis flag. The source author and canonical source identity are
on the parent record. Never export this map in a public snapshot or expose an
object link through the public dashboard. No media is marked analyzed.

## Validation and limits

Run synthetic tests before host rollout. Real acceptance requires an authorized
operator to run a representative image/video/PDF batch on localhost and
Laskin, confirm object integrity and the corresponding Mongo metadata, test
a failed upload and confirm text handoff is unchanged. Verify the public
snapshot exporter strips operational metadata. Coordinate with Analysis before
any future use of attachments. Cross-host object keys are deterministic;
simultaneous attempts may upload identical bytes, so schedule conservatively
until a distributed lease is added. No live credentials or host tests are
included in this implementation.
