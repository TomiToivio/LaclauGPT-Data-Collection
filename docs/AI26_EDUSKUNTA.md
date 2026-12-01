# AI26 Finnish parliamentary speech collection (#558)

The scheduler's `eduskunta_query` source searches the official public API
(POST https://api.eduskunta.fi/api/v1/search/quick-search) for `tekoäly`.
It rescans all bounded result pages daily, using actual page length and
reported total, not chronological rank. The normal AI26 publication floor
excludes earlier speeches from analysis handoff; matched earlier turns can
appear as context identifiers. Fresh and changed eligible speeches are
selected before pending translation retries, within existing tick limits.
Repeated current revisions are skipped. More than one tick may be needed
for the initial ingestion; count remaining candidates rather than claim
complete coverage after one run.

The canonical identity is a stable URN derived from the exact nested speech ID,
not a guessed permalink. The API URL and query are provenance; the official
human-readable transcript URL remains unresolved unless separately verified.
Original Finnish speech text is the evidence; the chair's procedural reply
is a separate metadata field. English translation uses the existing
news translation adapter, when available, and stays beside the original.
No published date is manufactured, no media is requested, and no stance
or direct reply is inferred from speaker identity, group or adjacency.

The existing canonical schema is unchanged; normalized fields are in
`source.raw_metadata`, original structured speech in `raw_capture.payload`,
and translations in `content.translated_text`. Party aliases are provisional
from the API's speech-time descriptor, not verified historical membership.
Wikipedia URLs are lookup candidates, not speech evidence or retrieved pages.
Matched neighbours are only keyword-selected turns in the same minutes
agenda, not a reconstruction of the entire debate. Full official minutes,
matter documents, non-keyword turns, verified membership and downstream
DA/DNA/export integration still require verification.

## Deployment gate

Public smoke on 2026-12-01: HTTP 200, total reported 926; offset 0 with
page size 1 returned one result, offset 20 with page size 20 returned 20.
The response has the documented nested speech text and ID. This is not a
complete sweep or proof of permission/limits beyond the observed requests.

On Laskin, review the inventory diff with
`python scripts/deploy_ai26_sources.py`, then use its normal reviewed
`--apply` workflow. Run the existing scheduler with the private AI26
configuration. Inspect the source outcome, counts, publication-floor
exclusions, pending translations and Mongo handoff. No Allas, media or
other study access is required. Do not report recovered coverage or
downstream analysis until the live records have been verified.
