# A local-only capture host: what it holds, and how to fold it back in (#494)

Written for the `NooPunk` workstation, which runs `ai26-capture.service` on the `ai26-localhost` profile. The
same shape applies to any host started with a local-only profile (`LACLAUGPT_DISTRIBUTED_CONFIG_BACKEND=local`,
`LACLAUGPT_RECORD_BACKEND=auto`, no MongoDB/Redis), and this note exists so the recovery is a procedure rather
than a guess.

## What such a host is, and is not

It is **not** an empty source. It captures normally and keeps everything in its own store and in
`<data_root>/normalized/*.jsonl`. The profile's header says so explicitly: the distributed mirror stays
disabled, and the JSONL is the recovery source for a later sync.

The shared database cannot see any of it, so in any per-source audit the host looks silent while it is in fact
the busiest one.

## Measure the gap before touching anything

```bash
python -m laclaugpt_data_collection.ai26_local_reconcile \
    --jsonl-dir data/ai26/normalized \
    --mongodb-uri "$LACLAUGPT_MONGODB_URI" --mongodb-database "$LACLAUGPT_MONGODB_DATABASE" \
    --host NooPunk
```

Read-only. It compares canonical identities and prints counts, never record content.

Measured on this workstation, 2026-11-30:

| | |
| --- | --- |
| local JSONL lines read | 13,149 |
| distinct local identities | 13,149 |
| present in the shared store | 3,426 |
| **missing from the shared store** | **9,723 (73.9%)** |

## What actually happens on the switch (corrected after doing it)

Two cases, and they behave differently — the first version of this note claimed only the second:

- **The mirror has never run** (no `.ai26-distributed-offsets.json`): `scan_once()` starts at offset 0, so the
  first pass after the switch replays the entire JSONL into the shared store. That is what happened on this
  workstation: 13,149 rows, `synced_total: 13149`, `rejected_total: 0`.
- **A mirror has run before** (offsets file present): the offsets advanced only after each row was accepted, so
  a mirror that once wrote to a local sink leaves them past the backlog and a later switch resumes beyond it.
  There, the profile switch and the backlog recovery are two steps, and the second one looks done when it is
  not.

Check for the file before assuming either.

## Procedure

1. **Stop the service.** `systemctl --user stop ai26-capture.service`.
2. **Preserve the state.** Copy `data/ai26/state.sqlite3` aside; it holds the offsets and the capture counters.
3. **Point the profile at the shared store.** In the untracked runtime env, set the record/cache/messaging
   backends to the distributed ones and supply the database and Redis settings. Credentials stay in that file,
   never in the repository.
4. **Check for `.ai26-distributed-offsets.json`.** Absent: the first pass replays everything, go to step 5.
   Present: move it aside (keep the copy) so the backlog is re-scanned, or those identities are skipped as
   already ingested.
5. **Start the service** and watch the first pass: `journalctl --user -u ai26-capture.service -f`. The counters
   should show `scanned` rising and `synced` following it, not `rejected`.
6. **Verify from the outside**, not from the log: run the reconcile command again. The gap should fall to zero
   (or to the rows the store legitimately refuses), and the shared store's count should rise by the backlog.
7. **Confirm the profile is text-only and current**: the service's `/status` should report the current commit,
   `capture_media_inline: false`, and `distributed.enabled: true`.

## What must not be done

- Do not delete `normalized/*.jsonl` or `state.sqlite3` until the reconcile command reports a zero gap: they are
  the only copy of the backlog.
- Do not switch the profile while the offsets still point past the backlog and call it migrated.
- Do not infer a host's health from the shared database alone: a local-only host is invisible there by design.

## Status of this note

Measured and then performed on this workstation on 2026-11-30: the profile was switched, the service restarted,
13,149 rows replayed with zero rejections, and the reconcile command reported a zero gap afterwards. The
procedure below is the one that worked, with the offsets case corrected afterwards.
