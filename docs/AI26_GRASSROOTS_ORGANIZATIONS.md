# Grassroots organization publications (#691)

The Finnish sampling stream covers public protest politics on all issues.
Environmental and anticapitalist movements are a priority stratum, not an
ideological classification. International coverage remains AI-related:
regulation, risks, economic power, labour, copyright, data centres and
autonomous weapons. Keep other orientations in the sampling frame.

Only organizational publications are authorized by this source inventory;
no individual activist monitoring, private spaces, member lists, event
attendee information or comments. Do not equate group identity with
the content of a statement; retain restricted grassroots handling.

Operational source URLs and overlays are in private storage, not this repo.
Merge reviewed manifest rows into the existing ignored runtime manifest by
canonical source URL. Merge the Instagram organization group into the existing
browser config without replacing other groups. Do not enable a paused arena
or change a production schedule without a validated authorized cutover.

| Platform | Route | Boundary |
|---|---|---|
| Web/RSS | existing web/RSS family | dated organization publications |
| Bluesky | existing public API | organization account, no member discovery |
| Instagram | existing browser roster | public organization posts, text-only |
| Telegram | telegram_channel | authorized existing Telethon session; validate public broadcast; no forwarded messages or replies |
| Threads | threads_account | approved public keyword search; exact author and permalink filtering; not a full profile feed |
| YouTube | youtube_source | bounded channel discovery, published captions only; no media references, no description fallback |

New Telegram and Threads rows should remain inactive until credentials and
access are verified. Configure credentials only in the private environment:
`LACLAUGPT_TELEGRAM_API_ID`, `LACLAUGPT_TELEGRAM_API_HASH`,
`LACLAUGPT_TELEGRAM_SESSION`, `LACLAUGPT_THREADS_ACCESS_TOKEN`.
Install the existing optional Telegram and YouTube extras if needed.
Threads uses Meta's documented [keyword-search API](https://www.postman.com/meta/threads/documentation/dht3nzz/threads-api?entity=request-34203612-b3b2c12a-7ce6-4d86-a3c6-6d31e3b66ea1).
A keyword match is not a timeline, and missing results are not evidence of
inactivity. Do not use unauthorized scrapers or follow private invite links.

YouTube rows may specify channel_url or video_urls, mode=transcript_only and
caption_languages (e.g. fi, sv, en). A caption gap produces a warning and no
analysis record. Metadata remains only for source identity and provenance.

Test one bounded cycle per source with restricted storage, verify public
organizational attribution, timestamp, canonical URL, source arena, no media
references or media downloads and repeat-run deduplication. No live credentials
or production verification were available for the implementation.

## Protest discovery tools (protest inventory, #247)

Two trackers are named by the research plan as **discovery** tools for grassroots and protest
material. Neither is an ingestion source, and neither is a sampling frame.

| Tool | What it gives | Status |
|---|---|---|
| [Carnegie Global Protest Tracker](https://carnegieendowment.org/features/global-protest-tracker) | Significant anti-government protests since 2017, curated | Reachable. Inclusion threshold misses smaller actions and protests aimed at firms — a silence here is not absence |
| [Global Protest Tracker](https://globalprotesttracker.com/) | Further protest event leads | Reachable, but its homepage yields **no machine-readable documentation**. Verify publisher, upstream sources, overlap with Carnegie, access method and terms before any automated use |

Rules that follow, and that the register at
[LaclauGPT docs/COMPARATIVE_SOURCE_REGISTRY.md](https://github.com/TomiToivio/LaclauGPT/blob/main/docs/COMPARATIVE_SOURCE_REGISTRY.md)
records in full:

- **A tracker supplies leads, not evidence.** An event found there still needs a source record with a
  canonical URL, a timestamp and an arena assignment before it enters the corpus.
- **Deduplicate across trackers while retaining each source's account** — two trackers describing the same
  march are not two protests.
- **Protest traces support claims about observed participants and discourse.** Estimating national sentiment
  requires a separate sampling design; a tracker cannot license it.
- **Identifiable participant testimony is not a dataset.** Keep it in separately governed storage.

Neither tool is wired into collection, and this entry does not authorise adding them. The global collection
rules remain target design until the Finnish parliamentary pilot is validated.

LaclauGPT
