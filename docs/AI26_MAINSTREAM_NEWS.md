# AI26 mainstream news (#553)

The five public example manifest rows use the `news_profile` adapter in
the canonical RSS runner. Deploy the updated source manifest through the
normal AI26 source deployment workflow. The rows are prioritized on each
scheduled RSS tick. Redis leases enforce the configurable per-row
`poll_interval_seconds = 7200` (two hours) when Redis is configured. The
existing record budget still bounds work; check `feeds_polled_names` for
starvation under high volume. Without Redis the regular tick is the cadence.
Only public article text is retained. No separate media stage is enabled.

Existing canonical `content.text` and `content.translated_text` carry the
original and English body, with title translation and provider in
`intermediate.translations`; no schema-version change is necessary.
A translation failure retains the original with status `retry`; the next
feed appearance retries it. Successful URLs are skipped in MongoDB.
The existing unique routing/URL index prevents duplicate persisted documents.
The translator runs with a bounded 90-second timeout per body/title.
Redis also claims URLs for 15 minutes before retrieval, limiting concurrent
fetches; without Redis, the unique Mongo identity still prevents duplicate
records. Redirect aliases can still overlap before canonicalization.

Install the `feeds` extra; the existing Firefox bridge requires Playwright
and a Firefox installation if HTTP fails. No deployment or live publisher
scraping is required for the synthetic tests. Google Translate is an external
service: review its terms and limits before enabling live collection.

## Experimental integrations (2026-12-01)
Run `python scripts/probe_news_integrations.py <package>` in an isolated environment with this project and
optional packages installed separately. No archive or international collection
is started. Do not make experimental adapters production dependencies.

- finnish-media-scrapers: inspect its runtime and extraction API; use a bounded
  adapter only if it can produce canonical records without archive crawling.
- news-please and newspaper: evaluate extraction from synthetic HTML, not
  their crawling/download functions. Compare metadata and extraction quality
  against the publisher-specific selectors first.

### Offline probe results

| Package | Result | Recommendation |
|---|---|---|
| finnish-media-scrapers 1.1.4 (MIT) | Yle fixture extracted; canonical round-trip passed | Adapter feasible. Older publisher layout assumptions and dependency pins (attrs, lxml, pyppeteer) warrant separate environment; no login/HS archive path. |
| news-please 1.6.16 | 1,111 fixture characters and title; canonical round-trip passed | Candidate for international extraction; heavy dependencies, keep isolated. |
| newspaper3k 0.2.8 | 1,135 fixture characters and title; canonical round-trip passed | Candidate in separate environment with lxml_html_clean. |

Installing newspaper3k and news-please together installed newspaper4k too;
both distributions share the `newspaper` import namespace and caused an
ImportError. Reinstalling newspaper4k without newspaper3k fixed news-please;
testing newspaper3k from a separate package path fixed the older extractor.
Review upstream licenses and maintenance before deploying international
adapters. No live archive or international news was fetched.

Live RSS smoke requests to all five publishers failed with connection errors
in the restricted development environment; actual publisher extraction,
Firefox fallback and Google Translate service performance require Laskin
validation before rollout. The offline probes establish API/schema compatibility,
not current publisher layout or translation accuracy.

## One source table, two collectors

The five sources are defined once in `collectors/news_sources.py`. This runner path and the standalone
two-hourly collector (`collectors/news_fi_sv.py`, see `docs/AI26_NEWS_FI_SV.md`) both derive from it, and
`tests/test_issue553_source_table.py` fails if they disagree on a selector, keyword, language, category leg
or paywall marker. Do not add a sixth source to only one of them.
