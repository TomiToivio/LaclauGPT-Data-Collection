# Finnish parliamentary arena: sources, verification and gaps (#651)

This document is the public inventory for the parliamentary arena. It records **what is
verified**, **how it was verified**, and **what is missing** — a missing handle stays missing
until a party or institution publishes it. Handles are never guessed: a wrong handle silently
collects the wrong person.

Roster and account lists are operational data and live in the private study configuration
(`collection/ai26/ai26.private.yaml` in `LaclauGPT-Private`). This file records the public
sources of truth and the coverage gaps.

## How a source enters this arena

1. The arena is defined by **public role and context**, not by ideology (#666): an MP's AI policy
   video and an Eduskunta API speech both qualify; a lab announcement does not.
2. The handle is taken from the **actor's own official page** and the page URL and date are
   recorded here.
3. If the actor publishes no account on a platform, the row is a **gap**. Gaps are tracked, not
   filled by inference.
4. Inclusion is a sampling decision. It is not a label, and it must not be read as one.

## Institutions (verified 2026-12-08)

| Actor | X | Instagram | TikTok | Verified from |
| --- | --- | --- | --- | --- |
| President of the Republic | `alexstubb` | `alexstubb` | — | presidentti.fi |
| Prime Minister's Office | `TPKanslia` | `tpkanslia` | — | valtioneuvosto.fi |
| Finnish Government | `valtioneuvosto` | `finnishgovernment` | — | valtioneuvosto.fi |
| Parliament of Finland | `SuomenEduskunta` | `eduskunta_riksdagen` | — | eduskunta.fi |

## Parties (verified 2026-12-08)

| Party | X | Instagram | TikTok | Verification and gaps |
| --- | --- | --- | --- | --- |
| Kokoomus | `kokoomus` | `kokoomus` | **gap** | kokoomus.fi publishes X and Instagram; no TikTok link on the site |
| Perussuomalaiset | `persut` (footer still uses the legacy `twitter.com` host) | `perussuomalaiset.rp` | **gap** | perussuomalaiset.fi |
| SDP | **gap** | `sosialidemokraatit` | `sosialidemokraatit` | sdp.fi publishes Instagram and TikTok; no X link |
| Keskusta | `keskusta` | `suomenkeskusta` | `suomenkeskustarp` | keskusta.fi |
| Vihreät | **gap** | `vihreat` | **gap** | vihreat.fi publishes Instagram only |
| Vasemmistoliitto | **gap** | `vasemmisto` | `vasemmistoliitto`, plus `jhl_vas` | vasemmisto.fi publishes Instagram and TikTok; `jhl_vas` added on the owner's instruction |
| RKP / SFP | **gap** | `sfprkp` | `sfprkp` | sfp.fi publishes Instagram and TikTok |
| Kristillisdemokraatit | `KDpuolue` | `kristillisdemokraatit` | **gap** | kd.fi publishes X and Instagram |
| Liike Nyt | **gap** | `liikenyt` | **gap** | liikenyt.fi publishes Instagram only |

Seventeen handles across nine parties, and eleven explicit gaps. Filling a gap requires a
published link; the party's own press page is the first place to look when it appears.

## Parliament, government and media (feeds)

Already in the collection manifest: the nine party press feeds, Yle Uutiset, Helsingin Sanomat,
Iltalehti, Ilta-Sanomat, Verkkouutiset, Demokraatti and Kansan Uutiset, all in the parliamentary
arena, plus the former FI27 feed rows merged on 2026-12-08.

Checked and **not added** on 2026-12-08, because the endpoint does not exist or does not answer:

| Candidate | Result |
| --- | --- |
| `valtioneuvosto.fi/feed` | 404 — the government site publishes no RSS at that path |
| `api.eduskunta.fi/api/v1/rss` | 404 — Eduskunta is an API, not a feed |
| `svenska.yle.fi/rss/nyheter` | 404 — Yle's Swedish feed needs the correct path before it is added |
| `hs.fi/rss/paauutiset.xml` | empty body; `hs.fi/rss/tuoreimmat.xml` is the working one already in the manifest |
| `suomenmaa.fi/feed/` | 403 to an ordinary client |

Eduskunta coverage comes from the API collector (`ai26-eduskunta.timer`), not from a feed. Its
search-query parameters are documented at `api.eduskunta.fi/#search-query-parameter`; every
request must be checked against that documentation rather than assumed.

## Multimodal attachments

| Platform | Extraction | Status 2026-12-08 |
| --- | --- | --- |
| X | `x_attachments` | photos, videos (highest-bitrate mp4) and GIFs; a card image is not an attachment |
| TikTok | `tiktok_attachments` | video from `playAddr`/`downloadAddr`; photo posts from `imagePost.images`; the cover is not an attachment. Verified on 60 captured records: 60 yielded a file |
| Instagram | `instagram_attachments`, plus `content.media_references` | the stored payload is caption-only, but the record's `content.media_references` carries the image and video URLs — **142 of 143** captured records have them, and the archive path already reads that field |

`media.download` was switched on for AI26 on 2026-12-08. Archived bytes are stored and checksummed;
analysis of them stays a separate, explicitly authorised step.

## Candidate pilot: Vasemmistoliitto 2027 (enumerated 2026-12-08)

The official gallery at `vasemmisto.fi/vaalit-2027/ehdokasgalleria/` lists entries behind age and
gender filters, so a plain page load shows a subset. Unioning those filters on 2026-12-08 gave
**20 listed candidates**.

- **16 publish an Instagram account** on their own candidate page; the handles are in the private
  study configuration, linked to their gallery URL.
- **No candidate page publishes an X account.** X is a recorded gap for this pilot, not an omission.
- TikTok starts with `@minjakoskela`, the owner's instructed starting point.
- The gallery grows as nominations arrive. The enumeration is re-run, never hand-edited, so a new
  candidate appears with their published link or not at all.

### Sitting MPs

The party's own MP list is the only acceptable route: a page per person, read from the party
domain. Read on 2026-12-08:

| Party | MP pages read | Publish their own account | Note |
| --- | --- | --- | --- |
| Vasemmistoliitto | 11 | **11 Instagram** | none publishes X or TikTok on the party page |
| Perussuomalaiset | 45 | **0** | the pages link the party account only; personal accounts are a gap |

A handle is accepted only when it contains the MP's surname — that is what separates a personal
account from the party's site-wide link, which appears on every page. The remaining seven parties
publish their MP list in other page structures (`keskusta.fi/meista/ihmiset/kansanedustajat/`,
`sfp.fi/kontakt/riksdagsledamoter/`, and unverified paths for Kokoomus, SDP, KD and Liike Nyt);
each needs its own pattern before it is read.

Re-running the enumeration on the other eight parties is the same procedure against their own
candidate pages once those pages exist. Sitting MPs are a separate, per-person verification job:
about two hundred people, each linked to a party page or an official profile, unverifiable ones
recorded as gaps. No personal account is added from a search result alone.

## What is not done yet
- **Manifestos.** Party programme PDFs are a document-ingestion task with dated versions, not a
  feed; nothing is ingested yet.
- **Instagram payload.** The raw payload still lacks media fields, so anything that reads only `raw_capture.payload` sees nothing. The record-level `content.media_references` is what makes archival work today; keeping the payload fields would make the extractor and the record agree rather than differ.
