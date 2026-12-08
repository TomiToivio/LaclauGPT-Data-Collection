# AI26 collection cutover (issue #614)

Owner decision 2026-12-08: former FI27 is a Finnish political communication sampling stream in AI26. This is a forward collection routing change, not a historical data migration. AI26 text-only remains binding. Do not copy records or enable media downloads. EP24 is out of scope.

## Host operator checklist

Use a reviewed, tested, pinned revision and private runtime config under data/. Do not start a parallel production scheduler from an example config.

1. Inventory current NooPunk and Laskin collectors, their enabled sources, destinations, leases and last successful cycles. Save private config backups and aggregate baseline counts. Retain the existing working AI26 browser capture.
2. Merge former FI27 public source definitions and private verified actor roster into the AI26 runtime source plan. Preserve provenance and language; keep existing disabled feeds disabled until verified. Deduplicate feed URLs and canonical source identity, not merely names. Keep the existing AI26 publication floor; set continuous operational collection's end date independently of manuscript deadlines. Do not overwrite the bounded public reference case.
3. For each former FI27 RSS/API source (including Eduskunta), conduct a bounded AI26 cycle with the existing collector, targeting the existing authorized AI26 MongoDB destination. Confirm persisted canonical URL, collection timestamp and sampling context. Do not treat source-family inclusion as AI relevance or ideology. If the cycle fails, restore the previous source schedule; otherwise retire its duplicate old polling job. Likewise cut over Laskin non-browser sources individually rather than stopping the whole host first.
4. Use the existing authenticated Firefox supervisor and verified private targets. Confirm actual in-roster parsed records from X, TikTok and Instagram, not network response counts. The recorded X profile/home-timeline mismatch, TikTok playlist-only responses and missing Instagram login need independent verification and fixes before declaring coverage. Do not weaken attribution guards to produce more rows. Collect text only; no binary fetch/upload.
5. Update existing daily collection and fleet health jobs in place to report one AI26 project with former FI27 sampling coverage separately. Verify there is a single owner per source and no new writes to the historical FI27 namespace after successful cutover. Keep that namespace and its backups intact. Do not delete historical scheduling files until rollback is no longer needed.
6. Verify restart restores the add-on and resumes persisted records; do not reboot without explicit operational approval. After 24 hours report per-platform/stream counts, newest capture times, failures, duplicate polling, attribution refusals, coverage gaps and storage/handoff health. Record which sources were unreachable. Verify public data boundaries; report aggregate metrics only.

## Acceptance

- [ ] Reviewed config and source plan deployed, AI26 destination verified.
- [ ] No duplicate polling or new FI27 writes after verified cutover.
- [ ] Finnish/Swedish RSS and parliamentary sources verified, plus X, TikTok and Instagram text capture.
- [ ] Canonical source identity and original provenance retained; no historical relabeling.
- [ ] Restart and 24-hour observation verified; daily monitoring updated.
- [ ] EP24 isolation and text-only policy preserved.

Prior #614 comments are historical evidence, not proof of today's live state. An active unit alone is not proof of source collection. Keep #614 open until the host measurements exist.
