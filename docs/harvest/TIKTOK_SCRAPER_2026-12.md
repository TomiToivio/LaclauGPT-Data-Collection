# Legacy harvest audit — LaclauGPT-TikTok-Scraper (#771)

Comparison of `TomiToivio/LaclauGPT-TikTok-Scraper` at **`356c3b1`** (last commit before the
archive notice) against this repository at `f0299cf`. Umbrella rule: harvest only *missing useful
behaviour*, with provenance and licence, and do not rewrite what already has a better equivalent.
The archive stays read-only; nothing was written there.

Licence: the legacy extension is **CC0 1.0** (stated in `Firefox/content.js`). Behaviour reused
here carries that provenance in the code comments that describe it.

## Summary

| Legacy surface | Status | Where |
| --- | --- | --- |
| Response-body interception with stream passthrough (`filterResponseData`) | **equivalent, better** | `browser/firefox/capture.js` forwards the site's stream byte-for-byte and adds platform matching for TikTok/X/Instagram |
| Auto-navigation tour with idle safety (`content.js`) | **equivalent** | `browser/firefox/navigation.js`, with a separate manual-mode gate |
| Post / search / playlist parsing | **equivalent, better** | `collectors/platforms/tiktok.py` (`_item_list`, `_search_items`, `_playlist_items`, `_universal_data`, HTML fallback) |
| Local ingestion API (`Node/index.js`, 5 endpoints) | **intentionally not ported** | Superseded by the single authenticated `/capture` route in `capture_server.py`; #772 forbids deploying an alternate ingestion API |
| **Comment list** (`/api/comment/list/`) | **NOT harvested** | forwards, parses to **0 records** |
| **User detail** (`/api/user/detail/`) | **NOT harvested** | forwards, parses to **0 records** |
| **Challenge/hashtag detail** (`/api/challenge/detail/`) | **NOT harvested** | forwards, parses to **0 records** |

## The measured gap

The legacy scraper stored three non-post TikTok responses through its Node endpoints
(`/tiktok/comment`, `/tiktok/author`, `/tiktok/hashtag`). The current extension forwards those same
responses — its header says so — but every extraction path in `tiktok.py` is post-oriented, so the
payload is accepted and discarded.

Measured with synthetic payloads (`tests/test_issue771_legacy_harvest_gap.py`):

```
comment   : posts=0
user      : posts=0
challenge : posts=0
```

This is worse than not capturing them. A forwarded payload costs the researcher the same attention
as a post, produces no record, and — because nothing reports it — looks like a quiet page rather
than a lost capture. It also means no *comment* or *account* metadata from the legacy era can be
reconstructed from this pipeline.

## Why this is documented rather than implemented here

A comment, an account and a hashtag are not publications, so they cannot be returned from
`capture()`, whose contract is "the posts contained in this response". Adding a side channel is a
schema decision that two other issues already own:

- **#772** defines how post notes and account notes are stored privately per session, joined by
  exact source record and exact platform account identity.
- **#774** defines the shared source-record MongoDB contract, and idempotent upserts that preserve
  notes and analysis on re-capture.

Implementing a third store here would create exactly the duplicate representation those issues
exist to prevent. So the gap is recorded, the current behaviour is pinned by a test that fails when
someone implements the channel, and the decision stays with the issue that owns the schema.

## Remaining gaps

1. Comment, account and challenge metadata are captured and discarded (above).
2. The legacy scraper's per-country query configuration (`SCRAPE_CONFIG`) has no equivalent; the
   current extension reads platform patterns from code, not from per-study configuration.
3. The legacy Node backend validated payload shapes before writing. The current single `/capture`
   route validates on the Python side; that difference is deliberate but not documented in a
   contract test.
4. No CI evidence for the Firefox layer exists in this repository — it is JavaScript and the test
   suite is Python. Only the Python parser is covered.

## Verification

```
pytest tests/test_issue771_legacy_harvest_gap.py   # 5 passed
```

Synthetic payloads only. No corpus data, no network call, no credential, no production change.
