# TikTok pilot targets: what was verified, and what only a browser can produce (#568)

The pilot exists to test the path **capture → immediate download → Allas upload → Roihu analysis** on a handful of
public accounts and two search surfaces. This note records what was actually measured on 2026-12-01 from the
collection workstation, and separates it from what needs the researcher's Firefox session.

## Targets, verified

Each target was fetched once the way a researcher's browser would, and the embedded page data parsed:

| target | handle checked | followers | videos (account's own count) | note |
| --- | --- | --- | --- | --- |
| `@distilled_ai` | yes | 10,200 | 18 | required |
| `@mauton1` | yes | 196,700 | 533 | required, Finnish |
| `@aiagentti` | yes | 2,951 | 10 | required, Finnish |
| `@tekoalyolli` | yes | 3,059 | 162 | Finnish candidate, **accepted** |
| `@minishagoel_ai` | yes | 53,400 | 379 | English candidate, **accepted** |
| `@mattrwolfe` | yes | 20,600 | 325 | English candidate, **accepted** |
| `@liamottley` | yes | 1 | 0 | **rejected**: one follower and no videos is not a test target |

The rejection is the point of verifying: the handle exists and the page loads, which is exactly why a
third-party listing is a lead and not a registration.

## Two surfaces that a plain fetch cannot verify

`https://www.tiktok.com/tag/tekoäly`, `https://www.tiktok.com/search?q=tekoäly` (with and without the volatile `t`
parameter) and the two English smoke surfaces all return **HTTP 200 with no embedded item list**: the video listing
arrives over XHR after the app boots. That is not a block and not an empty result — it is a client-rendered
surface, so its verification belongs to the browser session that captures those responses.

The verifier therefore reports three different outcomes and never conflates them:

- `ok` — items were embedded and parsed;
- `account_public_items_client_side` — the profile is public and states its handle and counts, but its video list
  is fetched client-side;
- `client_side_only` — a search or tag surface with no embedded listing;
- `blocked` / `unreachable` — an HTTP failure, reported as such.

## A parser bug the verification found

The profile page embeds its videos under `webapp.user-detail.userInfo.itemList`. The collector read
`webapp.updated-items` and `webapp.video-detail` only, so **a profile capture produced zero posts while the page
carried the account's videos** — a silent emptiness that reads as "this account has nothing". Fixed in
`collectors/platforms/tiktok.py` and in the Firefox extension (`browser/firefox/content.js`), both now reading the
profile list.

## Caps

`configs/ai26_tiktok_pilot_targets.toml` sets the pilot's own bounds, smaller than any production frame:

```
per_surface_cap = 10
total_cap       = 50
modality        = video          # image posts and livestreams excluded and counted
require_analysis_profile = roihu # no Laskin or localhost analysis for pilot media
```

`tools/verify_tiktok_pilot_targets.py` applies them per surface and in total, in configured order, and reports how
many would be kept and how many trimmed — so "a small sample" stays small when the surfaces are re-run.

## What remains, and cannot be asserted from here

1. **Live capture with the extension.** The three required profiles and the two search/tag surfaces must be
   captured in the researcher's Firefox session; a plain GET cannot produce their video lists.
2. **Immediate download and upload.** The queue and the upload verification exist (#569); running them needs
   Allas credentials and the researcher's browser, neither of which belong in this repository or in a session
   summary.
3. **Cron recovery job on the collection host**, and its no-overlap and crash-recovery behaviour.
4. **Roihu-only analysis** of a bounded sample, per Analysis #650 — no GPU capacity here, so nothing is claimed
   about it.
