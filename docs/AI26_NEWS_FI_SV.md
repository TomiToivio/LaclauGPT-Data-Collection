# Finnish and Swedish AI news (#553)

Five mainstream publishers, keyword-filtered, full article text, English translation beside the
original. Runs every two hours from Laskin.

## Two collectors, one table

This repository ended up with **two** news collectors, written by different sessions minutes apart:

- `collectors/news.py` — the **runner** path. Manifest `news_profile` rows feed it inside the hourly RSS
  rotation; it has the browser fallback and the budget hooks.
- `collectors/news_fi_sv.py` — the **standalone** path documented here: its own two-hourly wrapper,
  refusal accounting, status-reporting translation chain, no parser dependency.

Neither is redundant, so neither was deleted. What *was* removed is the overlap that can drift: the five
sources now live once, in `collectors/news_sources.py`, and both modules derive their own shape from it.
`tests/test_issue553_source_table.py` compares the two modules against the table and against each other
field by field — selectors, keywords, languages, the category leg, and the paywall markers — so a fix
applied to one path cannot leave the other silently wrong.

The historical names this collector uses (`yle_uutiset`, `svenska_yle`, `helsingin_sanomat`) are kept as
`ALIASES` for the manifest's short keys (`yle_fi`, `yle_sv`, `hs`), because they appear in logs and run
reports that must stay readable.

## The five sources

| source | feed | language | keyword | keyword matches in | body container | paywall |
|---|---|---|---|---|---|---|
| `yle_uutiset` | `yle.fi/rss/uutiset/tuoreimmat` | fi | `tekoäly` | title, description, **any category** | `article` | — |
| `svenska_yle` | `svenska.yle.fi/rss/senaste-nytt` | sv | `artificiell intelligens` | title, description, **any category** | `article` | — |
| `helsingin_sanomat` | `hs.fi/rss/tuoreimmat.xml` | fi | `tekoäly` | title, description | `article` | `Tilaajille` → excluded |
| `iltalehti` | `iltalehti.fi/rss/rss.xml` | fi | `tekoäly` | title, description | `div.article-body` | — |
| `ilta_sanomat` | `is.fi/rss/tuoreimmat.xml` | fi | `tekoäly` | title, description | `section.article-body` | — |

The rules live in one place, `collectors/news_fi_sv.py::SOURCE_RULES`, because the issue specifies that
the **category** leg applies to Yle only. A single shared "does it mention the keyword" predicate would
quietly widen HS, Iltalehti and Ilta-Sanomat.

## Three decisions that are not the obvious implementation

**The paywall check runs before the article request.** HS marks subscriber items
`<category><![CDATA[ Tilaajille ]]></category>`. The marker arrives with padding, in a case the publisher
does not guarantee, and `feedparser` exposes RSS categories as `.tags` rather than `.categories` — reading
only `.categories` silently drops the marker entirely. Detection happens on the feed entry, so a paywalled
item costs no request and cannot be half-collected.

**A missing container is reported, never papered over.** If a publisher redesigns and
`section.article-body` disappears, the record is refused with `body_status=missing_container` and the run
report names the URL. Falling back to the whole page would produce a record full of navigation that reads
like an article in every downstream statistic.

**The translation is a derived field, not a replacement.** `content.text` holds the original Finnish or
Swedish Markdown; `content.translated_text` holds the English machine translation, with
`translation_status` and `translation_backend` in the record metadata and a separate `translation`
provenance entry. A quotation always resolves to what the publisher wrote.

No media is downloaded: `media_references` and `file_references` are empty by construction.

## Requirements

The collector needs the repository's `[feeds]` extra (`feedparser`), plus `.venv/bin/python`:

```bash
.venv/bin/pip install -e '.[feeds]'
```

`deep-translator` is the separate, optional `[news-translation]` extra.

## Running it

```bash
# poll and extract, write nothing
.venv/bin/python scripts/collect_news_fi_sv.py --dry-run --json

# one publisher, two articles
.venv/bin/python scripts/collect_news_fi_sv.py --dry-run --sources yle_uutiset --limit 2

# the production wrapper (lock, env, per-run JSONL report)
bash scripts/run_ai26_news_collect.sh
```

Install and schedule (Laskin):

```cron
50 */2 * * * /bin/bash <repo>/scripts/run_ai26_news_collect.sh >> <repo>/data/logs/ai26-news-fi-sv.log 2>&1
```

The poll has its own `flock` (`data/tmp/ai26-news-fi-sv.lock`) and its own log, so a publisher redesign
cannot stop the hourly AI26 collection. Every run writes one JSONL report with per-source counts:
`entries`, `paywalled`, `no_keyword`, `admitted`, `bodies_ok`, `translated`, `created`, `errors`. Refusals
are counted by reason, which is what makes a quiet week distinguishable from a broken filter.

Disable translation for a run with `LACLAUGPT_AI26_NEWS_TRANSLATE=0`.

## Translation backend

`deep-translator` is an optional extra:

```bash
.venv/bin/pip install -e '.[news-translation]'
```

Without it the collector still runs: every record keeps its original text and carries
`translation_status=backend_unavailable`.

**Two backends, tried in order.** `deep-translator/google`, then `deep-translator/mymemory`. Google
answers `TooManyRequests` from this host on the very first request — measured on Laskin on 2026-12-01 —
so a single-backend implementation would have translated nothing while looking implemented. MyMemory
worked on the first attempt for the same text, and it needs language *pairs* (`fi-FI`, `sv-SE`, `en-GB`),
not bare codes; the mapping lives in `_MYMEMORY_PAIRS`.

A backend that dies mid-document is abandoned and the next one restarts from the beginning, so no record
mixes two engines. If every backend fails, the status is `failed` and `detail` names each failure
(`deep-translator/google: TooManyRequests; ...`), the original text is untouched, and the article is
still ingested — a broken translator must not cost a collected article.

Paragraph blocks are translated separately so the Markdown structure survives; a block longer than
`max_chars` (4,500) is refused as `too_long` rather than silently truncated.

## What is verified, and what is not

Verified live on 2026-12-01 from Laskin, `--dry-run --no-translate --limit 2`:

```
helsingin_sanomat  entries=100  paywalled=33  no_keyword=67  admitted=0
ilta_sanomat       entries=100  paywalled=0   no_keyword=99  admitted=1  bodies_ok=1 (6,008 chars, 46 blocks)
iltalehti          entries=20   paywalled=0   no_keyword=20  admitted=0
svenska_yle        entries=20   paywalled=0   no_keyword=20  admitted=0
yle_uutiset        entries=20   paywalled=0   no_keyword=19  admitted=1  bodies_ok=1 (1,149 chars, 7 blocks)
```

All five feeds answered, and the two admitted articles were extracted from their publisher containers
(Yle `article`, Ilta-Sanomat `section.article-body`). HS's 33 subscriber items were refused at the feed
level — no article request was made for them.

**Verified on 2026-12-01** end to end on a live Yle article: body `ok` (1,149 characters), translation
`ok` via `deep-translator/mymemory` after Google returned `TooManyRequests`, original and English text
stored in separate fields, provenance stages `collection` + `translation`.

**Also not verified:** whether HS's zero admitted articles is typical or a quiet window — 33 subscriber
items out of 100 suggests HS paywalls much of its output, and an AI story that is subscriber-only will
therefore never enter the corpus. That is the intended behaviour per the issue, but the resulting corpus
bias (HS contributes only its free AI coverage) is worth remembering when interpreting counts.
