# Finnish and Swedish AI-news collection (#553)

Five mainstream Finnish/Swedish publishers are sampled as one text-first
profile. The profile differs from the generic RSS collector in four places:
it filters before fetching, it fetches the article body, it converts editorial
HTML to Markdown, and it attaches an English translation to the same canonical
record.

## Sources and selectors

| manifest name | feed | scope | match | body selector |
|---|---|---|---|---|
| `yle_uutiset_ai` | `https://yle.fi/rss/uutiset/tuoreimmat` | Finnish public broadcaster | `tekoäly` in title/description **or category** | `article` |
| `svenska_yle_ai` | `https://svenska.yle.fi/rss/senaste-nytt` | Finland-Swedish public broadcaster | `artificiell intelligens` in title/description **or category** | `article` |
| `hs_ai` | `https://www.hs.fi/rss/tuoreimmat.xml` | Finnish national daily | `tekoäly` in title/description only | `article` |
| `iltalehti_ai` | `https://www.iltalehti.fi/rss/rss.xml` | Finnish tabloid | `tekoäly` in title/description only | `div.article-body` |
| `ilta_sanomat_ai` | `https://www.is.fi/rss/tuoreimmat.xml` | Finnish tabloid | `tekoäly` in title/description only | `section.article-body` |

Yle's site-wide feed cannot be narrowed by a technology section feed; the
category branch is therefore part of its matching contract. `match_categories
= false` for HS, Iltalehti and Ilta-Sanomat: a category alone does not qualify
an item. Categories are preserved in provenance for audit either way.

HS rows carrying the `Tilaajille` category are excluded **before** the article
fetch. A page that reveals a locked content tier (or a paywall marker) after
the fetch is skipped as well. A skipped paywall item is never replaced with
the RSS excerpt.

## Article body and Markdown

`extract_body` captures the first matching editorial element and converts its
visible structure to Markdown. It keeps headings, paragraphs, lists,
blockquotes and links; it drops scripts, styles, navigation and footer chrome.
If the selected element is absent, empty, or shorter than `MIN_BODY_CHARS`
(200 characters), the item is not stored: the cycle warning names the feed and
URL, and the next poll retries it. This is deliberate — an RSS headline must
never masquerade as full text.

## Fetching and the Firefox fallback

The default transport is the project's guarded HTTP/curl fetcher. A row may
declare `fetch_profile = "browser"` or leave `browser_fallback = true`; when
plain HTTP returns nothing, the collector asks the existing Firefox bridge
(`browser_fetch.firefox_fetch`) for the page. The browser path uses the same
public-host and size checks as the HTTP path, and the transport (`httpx`,
`curl`, or `firefox`) is recorded per record.

This is the repository's browser bridge, not the capture extension: the
extension observes platform API responses for X/TikTok/Instagram, while these
articles need a page HTML transport. No add-on installation is required for
the collector; the host needs Playwright plus a Firefox build only when a row
actually needs `browser`/fallback.

## Translation

The source language comes from the manifest row (`fi` or `sv`), not from a
guess. The collector translates the title and the cleaned article body to
English and stores:

- `content.text`: the original Markdown;
- `content.title`: the original title;
- `content.translated_text`: the English body Markdown, when successful;
- `intermediate.translations`: per-field status, backend, source/target
  language, translated title, and error detail;
- provenance metadata: `translation_status` (`translated`, `failed`,
  `unavailable`, `empty`, `not_needed`), `translation_backend`,
  `translated_title`, `translation_machine_generated` and
  `translation_original_preserved`. The English text is machine-generated,
  never source evidence; quotations and interpretation should use the
  preserved original.

Translation is chunked at paragraph/sentence boundaries below the provider's
character limit and retried twice with bounded backoff. If the provider is
unavailable or fails, the original record is still persisted with an explicit
`failed`/`unavailable` status; it is never dropped and never silently replaced.
A later poll that sees the same canonical URL can upsert the translation into
the existing record by `source_url`.

Install the optional provider:

```bash
pip install -e '.[finnish-news]'
# or the full non-browser stage:
pip install -e '.[phase1-non-browser]'
```

The provider endpoint is external; unit tests inject a deterministic
translator, so CI does not depend on Google being reachable. A missing provider
is a recorded status, not a collection failure. This environment could not
install/reach the optional provider during the live smoke test, so the Google
call itself remains a deployment-time check; run the focused suite with the
provider installed before relying on translated text in production.

## Deduplication

URLs are canonicalized with the shared identity function before storage.
Canonical duplicates are skipped within the batch (across the five feeds) and
again by the canonical store's `source_url` upsert across runs. The same
article fetched through `http` and a browser fallback keeps one identity.

## Scheduling and configuration

The rows are ordinary `[[feed]]` entries, so they participate in the existing
bounded feed window and provenance stamping. Each carries
`poll_interval_hours = 2`: the hourly stage includes them only on even UTC
hours, which is the two-hour cadence requested here. Change the field per row
if the study wants a different cadence; omit it for every-tick polling. Each
row can override `max_items` (default 20; the stage's per-feed budget still
caps it).

The public manifest is `configs/studies/ai26.sources.example.toml`. Runtime
source plans and credentials stay private under `data/`.

## Verification and feasibility

Implemented without adding a new parser dependency: the body extractor is
stdlib `html.parser` plus the existing guarded fetcher. Live checks on
2026-12-01:

- all five feeds returned HTTP 200 with parseable RSS;
- the Yle, HS, Iltalehti and Ilta-Sanomat selectors extracted substantive
  bodies from live articles;
- a live Yle item produced one canonical record with 1,528 Markdown characters,
  original title/body preserved, a deterministic injected English translation,
  `retrieval_transport=httpx` and `translation_status=translated` (the
  translation provider was injected for the smoke run; no production write);
- HS's current AI matches carried `Tilaajille` and were excluded before fetch;
- the synthetic tests cover category-only matching, title/description-only
  matching, all four body selectors, Markdown structure, paywall exclusion,
  duplicate URLs, fetch failure and translation failure/status.

`news-please`, `newspaper3k` and `finnish-media-scrapers` were assessed as
optional research adapters, not adopted into the core package:

| library | licence / runtime | observed fit | decision |
|---|---|---|---|
| `finnish-media-scrapers` 1.1.4 | MIT; Python `>=3.7.1,<4`; `lxml`, `beautifulsoup4`, `aiohttp`, `pyppeteer` | Publisher-specific `fms-html-to-text-{yle,svyle,hs,il,is}` extractors cover the same five layouts; its workflow is query/fetch/CSV oriented, and HS fetch needs subscriber credentials plus a bundled Chromium. That is incompatible with the no-paywall, no-media, single-record contract here. | Keep as a reference/probe adapter; do not add to production dependencies. The local selectors are the adopted extraction path. |
| `news-please` 1.6.16 | Apache-2.0; very broad dependency surface (Scrapy, database drivers, Elasticsearch, `newspaper4k`, …); no `Requires-Python` in the 1.6.16 metadata | General crawler/extractor; no Finnish-publisher selectors, and its transitive stack would duplicate the existing fetcher and storage contracts. | Not integrated now; a future international-source adapter would need an isolated optional extra and a record mapper. |
| `newspaper3k` 0.2.8 | MIT; `lxml`, `nltk`, `Pillow`, `requests`, …; no `Requires-Python` metadata | Best-effort extraction, explicitly weak on Finnish news according to the `finnish-media-scrapers` maintainers; unmaintained upstream discussion. | Not integrated; the selector extractor is more conservative and does not silently accept boilerplate. |

All three are licence-compatible for research use, but none is worth adding to
the active text-only pipeline merely to replace five verified selectors. The
feasibility conclusion is therefore an adapter boundary, not a dependency
change: if an international source later needs one of them, it should live in a
separate optional extra and produce the same canonical record contract.

`deep-translator` remains an optional provider extra because the
translation service is external and its availability is host-dependent.

Run the focused suite:

```bash
python -m pytest -q tests/test_issue553_finnish_news.py
```
