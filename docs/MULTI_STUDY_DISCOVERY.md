# Multi-study discovery (#571)

The generic instrument acquires public discourse once and retains independent
study discovery provenance. The approved [architecture](https://github.com/TomiToivio/LaclauGPT/blob/main/docs/architecture/MULTI_PROJECT_RESEARCH.md)
defines membership and question/context extensions downstream.

## Contract

- Canonical identity is the existing normalized `source_url`, never the study ID,
  a translation, MongoDB row ID, or an account label.
- Each independent discovery is a versioned event with source URL, study ID/version,
  source ID, capture ID and discovery timestamp. Retrying the same capture is
  idempotent; another source, study or capture creates another event.
- Discovery is neither a relevance verdict nor an ideological label. An undiscovered
  study may still be relevant. Step 0 must assess **each active study independently**,
  not just the studies that happened to discover a post. A planned/historical study
  is not scheduled.
- If every applicable active study has an explicit negative verdict, retain the
  source and the verdicts, mark it irrelevant to all and skip expensive analysis.
  Unknown or uncertain is not negative; preserve it for assessment/review.
- A Finnish politician discussing AI may be relevant to AI26 and FI27. Once both
  are active, perform reusable generic political discourse analysis once, then
  execute the versioned AI26 and FI27 questions/context extensions independently.
  Context is not source evidence. Do not force core analysis to adopt AI26-specific
  assumptions or labels. No automatic membership or ideological inference from
  party, source, keyword or discovery history.
- Example: Finnish housing-only campaign material may be FI27-only, overseas AI
  regulation AI26-only, and an unrelated entertainment clip neither.

## Opt-in adapter

`study_discovery.py` validates the source/study configuration and exposes
`StudyDiscovery.observe()` for a canonical record and an explicit discovery
event. Pass the single existing capture owner's record sink and a
`MongoDiscoveryLedger` bound to an explicitly provisioned private sidecar
collection (for example `ai26__discovery_events`). The sidecar uses a deterministic
event ID as MongoDB's unique `_id`; inserts are atomic, retries preserve the first
observation. Use a source_url index on the sidecar when provisioning it for real
work. No new fields are added to the canonical record schema (unchanged); the
independent discovery envelope is version 1.0.

The adapter skips an existing canonical capture rather than rewriting the source
or analysis handoff. New captures use the existing physical route (AI26 by
default). The existing collector remains responsible for source revision updates.
The canonical sink and sidecar are separate writes: if the second write fails,
retry the same capture ID. A crash can leave a source without its event until
retry; do not infer non-membership from the absent event. The current Mongo
routing index remains intact, including old collection variants; this opt-in
adapter does not migrate historical duplicates or change production dedup rules.

`configs/studies/discovery.example.yaml` is disabled globally and FI27 is planned,
disabled even if the global switch is enabled. No cron, default sink, source
manifest or deployment is changed. This is a tested shadow interface, not a live
FI27 collector.

## Existing-source coverage and FI27 proposals

Static repository audit, not a live corpus or endpoint count: the existing AI26
manifest contains Finnish institutional/government, Finnish public-interest and
labour, and Finnish news discovery sources. The Eduskunta speech adapter
(`eduskunta.py`, #558) preserves stable speech identifiers and original text,
so a future FI27 source can share that identity. Current AI26 query filters
do not establish coverage of all Finnish election discourse.

Proposed source families, all disabled pending researcher approval:

| Family | Proposed source | Limitation to resolve |
| --- | --- | --- |
| Parliament | Eduskunta plenary speeches and public parliamentary documents | Finnish/Swedish retrieval and election-window policy |
| Parties | Official party programmes, announcements and public campaign pages | Balanced list and scope; no inferred ideology |
| Candidates | Public candidate campaign websites and public political posts | Verify official accounts, sampling coverage and retention |
| News | Yle/Uutiset, Svenska Yle and other Finnish/Swedish election coverage | Distinguish journalist coverage from direct actor speech |

Verify current availability, terms, language balance, sampling/retention and
candidate lists privately before enabling any source. Live coverage counts
require an authorized read-only audit of the actual corpus. FI27 dates and
sampling are still researcher decisions. Restricted EP24 content is excluded.

## Validation and rollout

Synthetic tests cover shared URL normalization, independent study events,
replay idempotency, disabled source/study/global configuration, strict unknown
ID rejection and non-assignment of relevance. Before production integration,
test live storage permissions, concurrent captures and replay recovery,
frozen source revisions, membership/question context joins and dashboard
denominators under the shared contract. No activation is implied.
