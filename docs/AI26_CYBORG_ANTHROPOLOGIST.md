# Optional Cyborg Anthropologist Hermes tools (#519)

The portable role skill lives in `skills/cyborg-anthropologist/SKILL.md`.
Install it in the configured Hermes skill directory on each authorized worker.
It uses Hermes' web search/browsing and the normal collection backend, not a
second scraper or a new LLM provider. No live requests occur on import.

In a private AI26 distributed profile, install Collection with the
`distributed,feeds` extras and set `LACLAUGPT_AI26_HERMES_ENABLED=true`.
The same explicit flag on the ordinary scheduled RSS worker enables the
private recurring-feed overlay. Leave it off for the unchanged baseline.
Configure MongoDB and Redis through the existing private runtime settings;
never include credentials or actual source lists in the skill or logs.

Invoke with JSON on stdin (the caller must supply the stable task ID):

```sh
python -m laclaugpt_data_collection.integrations.cyborg_anthropologist <<'JSON'
{"operation":"collection.submit_urls","task_id":"fixture","candidates":[{"url":"https://example.invalid/article","discovered_via":"https://example.invalid/news","arena":"grassroots","reason":"Illustrative missed primary statement"}]}
JSON
```

- `collection.submit_urls`: at most 20 canonical public text URLs; real
  original page text, publication-time eligibility and normal
  DistributedCaptureSink persistence + handoff. No supplied LLM summary is
  accepted as evidence. Duplicate checks precede ingestion. Binary responses,
  missing dates, out-of-window records and failed fetches are rejected rather
  than represented as completed work. Dates/author metadata must come from the
  source; generic HTML extraction is not proof of complete article text.
- `collection.register_source`: task_id, homepage, feed_url, arena, reason.
  Initial allowlist is publisher-advertised same-host RSS/Atom only. The
  advertised feed must parse as RSS/Atom. Registration is a MongoDB upsert
  keyed by canonical feed URL hash; the ordinary AI26 RSS rotation merges
  enabled rows from `ai26__agent_sources`, deduplicates against the existing
  private manifest, and keeps its normal budget. The registry is private
  operational data, not a replacement for the audited public roster; export
  an authorized private snapshot to LaclauGPT-Private for recoverability.
  Unsupported accounts, cross-host feeds and browser-required sources remain
  proposals. Disable a registered entry by setting active=false in the private
  registry with authorized operator tooling. Safe feed retrieval refuses
  redirects, private addresses, non-XML content and oversized responses.
- `collection.field_report`: task_id, timezone-aware window_start/window_end,
  paper_revision, searches, observations (interpretation/evidence_urls/
  uncertainty), coverage_gaps, ingestion_outcomes, source_registrations,
  limitations. Stored idempotently in `ai26__agent_reports` as provisional
  ethnographic fieldnotes, separately from participant evidence; optionally
  emits a reference-only report_ready event. MongoDB is authoritative if Redis
  notification fails; retry can re-notify. Dashboard should deduplicate by ID.

Model choice and session isolation belong to the shared Hermes worker, not
these deterministic tools. #602 owns shared dispatcher/heartbeat/claim/lease
logic, cross-machine skill execution, RAG request routing, and deferred hourly
retry; #384 owns dashboard/report UI. This increment exposes role tools only;
it is not a replacement transport, standalone autonomous discovery process,
or installed cron job. The common Paper 1 methodology resource should be
shared by all three role skills when available.

No private runtime, model, Hermes process or actual Mongo deployment was
modified. Verify configured worker ACL, private source-overlay backup, actual
first collection outcome, shared RAG, Hermes web-search quality and manual
scientific validation before claiming deployment. DNS validation is not a
substitute for production egress controls (including DNS rebinding defense).
