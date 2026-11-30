# AI26 is text-only (#491)

Tomi's directive of 2026-11-30: AI26 collects and analyses **text, metadata and provenance**. It does not
download, queue or upload media binaries, does not write raw-object blobs to Allas, and must not need object
storage credentials, quota or network access to run. Multimodality stays dormant behind a switch for a later,
explicit authorisation; EP24 is outside this policy.

## What the policy changes

`text_only.text_only(project_id=…)` is true for `ai26` unless `LACLAUGPT_AI26_TEXT_ONLY=0` says otherwise. It
is consulted in one place — `DistributedCaptureSink` — because every AI26 path goes through it: the
collection CLI, the Firefox browser backend on the localhosts, and the Laskin runner.

Under text-only the sink:

- **never constructs an object store**, so no Allas client is opened and no endpoint is contacted;
- **validates the profile as a filesystem profile**, so a missing bucket or missing credentials is not an
  error — they are simply not part of the run;
- keeps the raw JSON payload inside the canonical MongoDB record, which is where it already lives: measured on
  2026-11-30, **10,378 of 12,921 records carry a stored `raw_capture.payload`**;
- writes **no** `provenance.metadata.raw_capture_pending` marker, because nothing is deferred;
- reports `text_only: "true"` and `object_store: "disabled (text-only…)"` in `smoke_check()`, so `/status`
  and the cycle log say what the run is rather than implying a bucket it is not using.

`raw_replay.replay_pending(..., upload_disabled=True)` refuses to upload and writes nothing. Existing markers
are historical evidence gaps and are left exactly as they are: measured on 2026-11-30, **3,034 records** carry
`raw_capture_pending = quota_exhausted`. They are not recovered, not deleted, and not retried — the report
counts them so an operator can see they were seen.

## What it deliberately does not do

- **No deletion.** Allas objects, historical references and pending markers stay untouched.
- **No backfill of missing raw objects.** One-shot web and scholarly fetches cannot be reconstructed; the
  records keep their text, metadata and provenance, and the gap is documented rather than papered over.
- **No media fetching on the localhost.** The Firefox backend already runs with a filesystem object backend
  and inline media capture off; the policy makes that independent of the ambient environment.
- **No claim about analysis.** The analysis side is unaffected by this switch: it reads records, not objects.

## Turning multimodality back on

`LACLAUGPT_AI26_TEXT_ONLY=0` restores the object-store path, including S3 validation and raw-object uploads.
That should only be set when media collection is authorised again, and it is worth remembering why the switch
exists: with an object store configured and a quota refusal, every record quietly gains a
`raw_capture_pending` marker that nothing resolves. A corpus that looks like it is waiting for evidence it will
never get is worse than one that says it is text-only.

## Verification

```bash
python -m pytest tests/test_issue_491_text_only.py -q
```

Nine tests, all with the object store replaced by one that fails if it is constructed or used: the policy's
default and override, a sink built with full S3 settings that opens nothing, a sink built with *no* bucket or
credentials that still runs, the smoke check naming the policy, and a replay that neither uploads nor writes a
marker.
