# Minet as an optional text-fetch backend (#517)

Minet has been listed in the `web-mining` extra for a long time, which is not the same as being
usable. This document covers the one capability that is now operational and explicitly **not**
covered, because "an installed dependency" and "an integration" are different things.

## What it does

`src/laclaugpt_data_collection/collectors/minet_backend.py` fetches **public HTML pages** and returns
their text, through `minet fetch` — the CLI surface Minet documents and versions.

```python
from laclaugpt_data_collection.collectors.minet_backend import fetch_pages, page_provenance

pages = fetch_pages(["https://example.org/article"], threads=4, timeout=30, retries=1)
for page in pages:
    if page.ok:
        ...  # page.body is the HTML, page.resolved_url the post-redirect URL
```

`scripts/collect_minet_pages.py` turns that into canonical records in the shared AI26 store:

```bash
pip install -e '.[web-mining]'
python scripts/collect_minet_pages.py --url https://example.org/article            # dry run
python scripts/collect_minet_pages.py --urls-file seeds.txt --seed-label "my seed" --apply
```

## Why a subprocess and not an import

Minet pulls in Playwright and a scraper stack. Importing it at module level would make the *core*
collector depend on an optional dependency, so the backend shells out instead: `shutil.which("minet")`
is the feature detection, `minet --version` is recorded in provenance, and a missing executable is one
clear `MinetUnavailable` that names the install command. Nothing else in the repository imports Minet.

## What it will not do

- **No media.** `--only-html` is passed and no PDF, image, audio or video path exists. AI26 stays
  text-first and no object storage is touched.
- **No credentials, cookies or tokens.** No cookie jar, no login flow, no CAPTCHA handling.
- **No second all-platform scraper.** Minet's platform modules (twitter, reddit, telegram, …) are not
  wired into this backend; the existing collectors keep those sources.
- **No crawling.** It fetches the URLs it is given, once each. Discovery is the caller's job.

## Defaults, limits and rollback

| setting | default | meaning |
| --- | --- | --- |
| `threads` | 4 | minet worker threads (`-t`) |
| `timeout` | 30 s | per-request timeout (`--timeout`) |
| `retries` | 1 | minet retry count (`--retries`) |
| `max_redirects` | 5 | redirect chain bound (`--max-redirects`) |
| `throttle` | 0 s | pause between requests (`--throttle`), set it for politeness on small sites |

**Rollback is the absence of the flag.** No scheduled job calls this script, no existing collector
imports it, and nothing is enabled by default. Removing the `web-mining` extra or simply not running
the command returns the repository to exactly its previous behaviour; the test suite proves the rest
of the package imports with Minet absent.

## Provenance on every record

Beyond the standard canonical fields (source URL, native id, author, original timestamp, capture
timestamp, language, full text, dedup identity), the provenance metadata records:

```
backend            minet
backend_version    minet 4.2.1 (2025-12-02)      ← recorded per record, not per deployment
seed / query       what selected these URLs
visited_url        the URL as given
resolved_url       after redirects
http_status        e.g. 200, 403
mimetype           application content type from the fetch
fetched_at         minet's own UTC timestamp
body_sha256        checksum of the fetched bytes
extracted_chars    characters the extractor kept
text_only          true
```

Identity is the canonical URL (defragmented, trailing slash trimmed), so the same page fetched twice
is one record: re-running the demo command reports `present` and inserts nothing.

## Demonstrated on public material

Run on 2026-11-30 against two public, non-sensitive pages, through the real Minet 4.2.1:

```
https://www.eff.org/issues/ai     200   7,438 chars   "Artificial Intelligence | Electronic Frontier Foundation"
https://www.csc.fi/en            200   8,190 chars   "Front page - CSC"
re-run                            present, present   (no duplicates)
```

Both records carry `backend: minet`, the version above, the seed label, `text_only: true` and the
body checksum. **These two pages are a backend demonstration, not an AI26 sampling decision** — they
entered the corpus labelled with the demo seed and must not be read as discourse data. If that is
unwanted, delete by `provenance.0.metadata.seed == "issue-517 backend demo"`.

## Comparison with the existing adapters

| | Minet backend | RSS | Platform APIs (X, Bluesky, Mastodon) | Browser capture | Statement backfill |
| --- | --- | --- | --- | --- | --- |
| Job | fetch given pages → text | follow feeds | read timelines/search | authorized session capture | fetch named URLs |
| Text completeness | good article text (readability) | feed summary + body enrichment | post text only | as rendered | full article / PDF pages |
| Provenance | backend + version + seed + checksum | feed URL + item id | platform ids | capture metadata | manifest + checksum |
| Reliability | depends on the page; 403s are common | stable | rate-limited, tokens | human in the loop | depends on publisher |
| Maintenance | one CLI dependency | low | per-platform drift | browser + extensions | low |
| ToS/ethics | robots-respecting public pages; no bypass | feeds are published for syndication | platform terms | authorized sessions only | publisher terms |
| Best use | one-off retrieval of named public pages | ongoing monitoring | ongoing discourse capture | sites that block bots | curated corpora |

**Where Minet adds something:** it is the cheapest way to turn a list of public URLs into article
text with a reproducible, versioned backend — useful for source discovery outputs, reference reading
and small supplementary corpora. **Where it does not:** it is not a substitute for the platform
collectors (no timelines, no rate-limit handling per platform) and not for the browser path (no
authorization, and it cannot pass a bot wall — which is the correct behaviour, not a limitation to be
worked around).

## Follow-ups that the working code supports

- A `[[minet_source]]` manifest block so Minet-backed targets are declared like other sources rather
  than passed on the command line.
- Reusing `page_provenance()` in the browser capture path, which currently records less about the
  fetch itself.
- A per-host politeness profile (throttle and concurrency by domain) once more than a handful of
  URLs is fetched per run.
