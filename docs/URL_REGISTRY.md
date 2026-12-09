# URL registry: reserve before fetching, never collect twice

`src/laclaugpt_data_collection/url_registry.py` implements the durable identity layer the AI26
collectors need before Stage 0 can gate anything (issue #273, incoming-queue section).

## Why a registry and not an in-memory list

Two collectors on two hosts were each keeping their own "seen" set. The same URL arriving by RSS on
Laskin and by browser capture on NooPunk was therefore two fetches, and a collector that crashed
mid-fetch left no trace that the URL had ever been attempted. The registry answers three questions
durably, per project:

* **Has this been collected?** Once `collected_at` is set the URL is never fetched again
  automatically; an authorised replay reads the stored record instead.
* **Is someone fetching it right now?** A reservation is a *lease*, not a lock: it expires, so a crash
  becomes a retry rather than a permanent loss.
* **Is it fresh enough?** The live workflow processes only posts published inside a hard seven-day
  window, evaluated when the URL is selected, when it is promoted and when a worker starts.

## Identity

`url_key()` hashes `canonicalize_source_url()`, the same canonicaliser the canonical record uses, so a
registry entry and a stored record cannot disagree about identity. Scheme and host are lowercased, a
trailing slash is dropped, tracking parameters (`utm_*`, `fbclid`, …) are removed, and X/Twitter share
parameters are stripped — a post shared with `?s=20&t=…` is the same post.

Meaningful query parameters are preserved: `?id=42` and `?id=43` are different documents.

## Lifecycle

```text
reserve ──▶ RESERVED ──▶ mark_collected ──▶ collected_at set (terminal for fetching)
   │              │
   │              └──▶ mark_failed ──▶ lease released, attempts + 1, retryable
   │
   └── lease_busy (another collector holds it)   already_collected (never re-fetch)
```

Statuses are `pending`, `approved`, `not_approved`, `expired`. **Expiry is not rejection**: an expired
held record is retained, marked `expired`, and counted separately, because "we did not get to it" and
"we decided against it" are different research facts.

`may_process(url, now)` is the single question a worker asks before spending money: approved **and**
fresh. It returns the reason it refused (`not_approved:pending`, `not_fresh:too_old`,
`not_fresh:unknown`, `unknown_url`), so a refusal is diagnosable instead of silent.

## Freshness arithmetic

`publication_freshness()` classifies a timestamp as `fresh`, `too_old`, `unknown` or `future`:

* a record **exactly** on the 168-hour boundary is eligible;
* one second older is not;
* a missing or unparseable date is `unknown` → metadata review, never "fresh";
* a date more than an hour in the future is `future` → metadata review.

A post published nine days ago but collected one minute ago is `too_old`. Collection time is not
publication time, and the live workflow is about the latter.

## Storage

`MemoryStore` for tests and single-process collectors; `MongoStore` for the deployed one. The Mongo
reservation is a single atomic `find_one_and_update` upsert on a unique index over
`(project_id, url_key)`, with `ensure_indexes()` creating the compound unique index, a status index and
a lease index. `pymongo` is imported lazily so the registry works on a machine without the
`distributed` extra.

## What this does not do yet

Promotion into the processing collection and its transaction/outbox is the next step, together with
the CSV archival of promoted and unexpired records. The registry deliberately owns identity, not
routing.

## Editing note

This document is edited collaboratively by the collective intelligence: an assemblage of Tomi Toivio
(tomi.toivio@helsinki.fi) + LaclauGPT + Language + Internet.

LaclauGPT
