# Merging FI27 into AI26 (issue #651)

AI26 is the single active study. FI27's scope — Finnish parliamentary and
electoral communication — becomes AI26's **parliamentary arena extension**
rather than a second study. This note records what the merge actually changed,
what it deliberately left alone, and how to verify either claim.

Status: sampling-metadata increment merged into AI26's codebook and public study
example. No record was moved, relabelled, duplicated or deleted.

## 1. What "merge" means here

| Question | Answer |
| --- | --- |
| Is FI27 deleted? | No. `configs/studies/fi27.collection-codebook.yaml` stays exactly as it was (`fi27-collection-v1`) and remains the record of what FI27 sampled. |
| Do stored FI27 records change? | No. A record's `study` field is provenance. Rewriting it would destroy the distinction the merge exists to preserve. |
| What did change? | AI26's codebook (`ai26-collection-v4`) declares the FI27 lineage and carries the FI27 actor categories, FI/SV discovery terms and platform design into the `parliamentary` arena; the public example records the merge and the sampling start. |
| Can the two strata be pooled? | Only through an explicit, documented mapping in the analysis layer. Collection never rewrites the stored study identity. |

The machine-checkable half of that promise is `tests/test_issue_651_fi27_merge.py`:
FI27's terms, actor categories and platforms must remain a subset of AI26's
parliamentary arena, the FI27 codebook must keep its old version string, and the
merge must not widen AI26's collection window or enable a platform no stage can
feed.

The half a public test cannot check is the store. "No record loss and no
duplication" is verified against the private store — count by `study` before and
after, and confirm the counts are unchanged — not against a fixture.

## 2. The merged arena

The parliamentary arena keeps its AI26 focus (parliamentary, electoral,
governmental and regulatory discourse **about AI**) and widens the frame to
Finnish national politics, because AI-governance articulation only makes sense
inside the political discourse it sits in.

- languages: `fi`, `sv`, `en`
- scope: open-ended; the 2027 election is a context and a milestone, never a
  collection stop date
- actor categories: parliament and parliamentary groups; public candidates and
  elected politicians; government and ministries; political parties; mainstream
  news media; public civil society and political organizations
- discovery terms: FI/SV vocabulary carried verbatim from FI27 (see the codebook)
- platforms (design, inherited): `eduskunta`, `rss`, `web`, `x`, `bluesky`,
  `mastodon`, `tiktok`, `instagram`

Two boundaries hold the arena honest:

1. **A parliamentary item is not an AI item.** Term match is a retrieval cue;
   relevance is still assessed downstream, item by item.
2. **Design is not reachability.** `tiktok` and `instagram` are declared in the
   arena's design and stay `enabled: false` in the public study example until a
   stage with an active source can feed them. `eduskunta`, `rss` and `web` are
   reachable by the browser-free stage today; the browser platforms are deferred
   to the browser node, not dropped from the design.

## 3. Party coverage and the Vasemmistoliitto pilot

Expansion is party-by-party and ends at every parliamentary party. **Vasemmistoliitto
is the first technical pilot, not an ideological preference**: it exercises the
candidate-gallery, RSS and Eduskunta paths end to end, and pilot order carries no
sampling or analytical significance.

Per candidate, the inventory must record the officially listed name, party,
constituency when published, the official listing URL, verified public website and
social accounts, and a verification date. Missing data is recorded as missing — a
handle, constituency or account is never inferred from a name, a party or another
platform. Nomination lists change, so the inventory is refreshed on a schedule and
each row keeps its verification date.

Source: <https://vasemmisto.fi/vaalit-2027/ehdokasgalleria/>.

The rule that governs every party, including this one: party membership, account
inclusion and content volume are sampling facts, never ideology labels and never a
measure of importance. Collected public professional and political activity is not
used for targeted political persuasion, and private contact details are out of scope.

## 4. Rollback

The increment is additive and reversible:

1. `git revert` the merge commit; the codebook returns to `ai26-collection-v3`.
2. Nothing operational ran during the merge, so no collector behaviour has to be
   undone. Any runtime copy of the codebook (`data/config/…`) is refreshed from
   the repository on deploy, not at import time.
3. Stored FI27 and AI26 records were never touched, so there is nothing to restore.

## 5. Not in this increment

Recorded so nobody reads the merge as more than it is:

- Eduskunta API parameter, pagination and incremental-update verification.
- Vasemmistoliitto RSS (`https://vasemmisto.fi/feed/`) and the Finnish newspaper
  feed additions, with their article-extraction and paywall constraints.
- The private candidate/account inventory itself (authorised private storage only).
- Manifesto ingestion with dated versions and document types.
- One canonical codebook shared by Collection, Analysis and Visualization. That
  decision spans three repositories and two other owners; this repository can
  propose the shape, but it cannot unilaterally redefine a locked analysis input.
- Private dashboard editing of the codebook.
