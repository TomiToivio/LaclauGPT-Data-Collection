# NooPunk continuous AI26 + FI27 collection (#614)

**Status: configuration templates ready for integration; no live deployment verified.** Collection first, no schema migration. Use the reviewed release or pinned validated revision, not an arbitrary development checkout.

## Configuration

- `configs/studies/fi27.example.yaml`: browser/source settings; open-ended window uses the existing loader's maximum date sentinel. Copy privately and fill verified public actor targets.
- `configs/studies/fi27.collection-codebook.yaml`: sampling categories and FI/SV discovery terms, not analytical labels.
- `configs/studies/noopunk.discovery.example.yaml`: explicitly enabled two-study discovery configuration for the existing opt-in StudyDiscovery adapter. Loading this alone does not start a scheduler or browser capture. The default shadow config remains unchanged.

Use one authorized physical MongoDB capture sink and the existing discovery ledger for AI26/FI27 provenance. Keep the existing capture-owner route and record identity; do not instantiate separate physical sinks per study; independently record each discovery event and retry failed event writes using the same capture ID. No historical migration. Shared Allas for FI27 authorized attachments; AI26 remains text-only (no new binaries or raw object uploads). EP24 stays isolated.

## Operator rollout (requires real host access)

1. Inspect NooPunk's current checkout, Firefox profile/extension, native capture service, scheduler, MongoDB and Allas connectivity. Check Laskin's active jobs and establish the intentional source-worker ownership; do not stop working producers before the replacement is verified.
2. Install reviewed configuration privately. Populate existing browser account target settings for FI27 TikTok/Instagram/X and AI26 X, preserving explicit study/source provenance. Connect the existing StudyDiscovery adapter at the authorized capture boundary; verify that both study events can refer to the same stored source. Existing shadow implementation is not already connected to all production collectors.
3. Reuse existing collection tools with supervised finite timeouts (see #600/#611); operate Firefox continuously using a persistent authorized session, not a bypass of login/challenges. Keep independent source schedules and retry/backoff. Do not send private credentials to logs or Git.
4. For #602 use the audited AI26 manifest's Yle, Svenska Yle, HS, Iltalehti, IS and Eduskunta rows. Dry-run `scripts/deploy_ai26_sources.py` against private deployment settings and retain previously active sources unless a separate removal is approved. Verify actual polling and first new qualifying records. FI27 must not inherit AI-only keywords for all-source discovery: use the general politics cues in the codebook and the existing Eduskunta adapter with FI27-specific query selection.
5. For #601 verify a genuinely new X capture timestamp (not replay/ingestion) after the producer restarts; preserve the historical cutoff until that happens. Do not mark the stratum healthy just because the Firefox process is alive.
6. Verify both study tags on an overlapping item, persistence, FI27 attachment upload and AI26 absence of media bytes. Check independent failure behavior, reboot/restart and counts by project/platform over 24 hours. Document unavailable collectors honestly.

## Public discovery entry points (not an operational watchlist)

Use party and candidate official pages for account verification; do not infer handles. Starter discovery references: [Kokoomus election page](https://www.kokoomus.fi/eduskuntavaalit/), [Helsinki SDP candidate page](https://helsinki.sdp.fi/eduskuntavaaliehdokkaat-2027/), [Lapland SDP candidates](https://lappi.sdp.fi/vaalit/), [Parliament](https://www.eduskunta.fi/), [Government](https://valtioneuvosto.fi/), and the other parties' official websites and district candidate lists. The links are discovery seeds only, not a balanced inventory or proof of account ownership. Include all relevant parties and other public actors; verify every account independently. Candidate lists may be incomplete while nominations are underway. Keep verified target rows privately: actor, public role/category, platform, public profile URL, verifying official page, date, sampling rationale. Do not publish private watchlists.

Easy first sources: existing audited Finnish news RSS, open Eduskunta API, public official government/party releases; verify source availability on host. No paywall bypass. Subsequent coverage: European Parliament elections across countries, public political communication outside election periods, and AI26 global research, policy, industry and civil society sources.

## Open acceptance gates

Live Firefox and other producers, shared MongoDB/Allas permission verification, actual cross-study tagging, confirmed account inventory, first qualifying source records, continuous schedule and 24-hour evidence. No claim that configuration alone resolves these gates.
