# Finnish Parliament speech collection (#558)

The tracked AI26 manifest contains `eduskunta_ai_speeches`, a web-source
adapter run through the existing Laskin scheduler and MongoDB handoff.
Use the normal deployment manifest workflow; this change does not install
or activate the runtime configuration. The scope is keyword-selected text
(`tekoäly`), not all speeches. No media or Allas is involved.

The POST request uses the supplied nested search response contract, with
20 results per page and a configurable 100-page bound. Each run rescans,
deduplicates speech IDs and compares content revision plus translation
status in MongoDB. Only publication-window records are admitted; older
matches are counted within the scan, not collected as observations.
The scheduler write budget limits each run, so an initial sweep may
require multiple ticks. Translation-pending records are retried from
MongoDB independently of search availability. Finnish original text is
never modified. Existing handoff fields carry the translated text and
translation provenance; no canonical schema version change is necessary.
Amended speech text is retained in a bounded ten-entry revision history.

Identity is a stable semantic URN, not a clickable URL. The verified API
endpoint is recorded as provenance; a canonical official transcript
permalink remains null until verified. The API example is from issue #558,
not an independently captured live response. The synthetic tests reproduce
the supplied structure; they are not a full copy of the 20-result fixture.

## Analysis boundary

`source.raw_metadata` carries speaker identifier, role, raw party descriptor,
group, matter, agenda, referenced documents and separate chair utterance.
Known party descriptors have candidate Finnish/English names and Wikipedia
URLs, explicitly unverified against historical membership; no stance or
party affiliation is inferred from the group. Context currently comprises
only other keyword hits from the same minutes and agenda, ordered by
speech time, not inferred response edges. Full agenda reconstruction,
official permalink resolution and authoritative historical affiliation
require confirmed documented endpoints and live validation. DA/DNA should
use only original Finnish evidence spans, treat translation as assistance,
preserve person/speech identities and avoid duplication or adjacency-as-stance.
The collector does not assign concepts, polarity or ideological labels.

## Validation

Live POST failed with DNS resolution errors in the restricted development
environment. Before deployment confirm OpenAPI contract, pagination limits,
full minutes and membership endpoints, official permalink and live translation.
Verify a small smoke sample on Laskin before an initial sweep, and report
counts, pending translation, latest dates and downstream metadata/graph
compatibility. No production deployment has been attempted.

PR #564 also reports a public API smoke on 2026-12-01: HTTP 200, total 926,
with one result at offset 0 (page size 1) and 20 at offset 20. This is
reported evidence, not a complete scan or independent deployment validation.
