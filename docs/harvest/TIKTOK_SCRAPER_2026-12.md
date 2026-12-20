# Legacy harvest audit — LaclauGPT-TikTok-Scraper (#771)

Comparison of `TomiToivio/LaclauGPT-TikTok-Scraper` at **`356c3b1`** (last commit before the
archive notice) against this repository at `f0299cf`. Umbrella rule: harvest only *missing useful
behaviour*, with provenance and licence, and do not rewrite what already has a better equivalent.
The archive stays read-only; nothing was written there.

Licence of the legacy extension: **CC0 1.0** (stated in `Firefox/content.js`).

## Result: the harvest is complete

| Legacy surface | Status | Where |
| --- | --- | --- |
| Response-body interception with stream passthrough (`filterResponseData`) | equivalent, better | `browser/firefox/capture.js` — forwards the site's stream byte-for-byte, adds TikTok/X/Instagram matching |
| Auto-navigation tour with idle safety (`content.js`) | equivalent | `browser/firefox/navigation.js`, with a separate manual-mode gate |
| Post / search / playlist parsing | equivalent, better | `collectors/platforms/tiktok.py` (`_item_list`, `_search_items`, `_playlist_items`, `_universal_data`, HTML fallback) |
| Comment list, user detail, challenge detail | **harvested** | `collectors/platforms/tiktok_extras.py`, registered in `AUX_PARSERS` as `tiktok_comment` / `tiktok_user` / `tiktok_challenge` |
| Local ingestion API (`Node/index.js`, 5 endpoints) | intentionally not ported | superseded by the single authenticated `/capture` route; #772 forbids an alternate ingestion API |

The auxiliary families use distinct platform-kind values so their dedup keys cannot collide with
posts — a comment is never counted as a publication. That property is pinned by
`tests/test_issue771_legacy_harvest_contract.py`.

## A correction worth recording

An earlier draft of this audit claimed the three non-post endpoints were "captured and discarded".
That was **wrong**. It probed `tiktok.capture`, which is the post parser, and concluded from the
empty result that nothing consumed the payload. The auxiliary families had their own module all
along, wired through `AUX_PARSERS` into `normalize.py`.

The mistake was one of method, not of care: an empty return from the wrong module looks exactly
like an absent feature. The corrected contract test asserts the positive behaviour, and the
document keeps the episode so the next auditor checks `AUX_PARSERS` before concluding a legacy
surface is missing.

## Remaining gaps

1. **No equivalent for the legacy per-country query configuration** (`SCRAPE_CONFIG` with
   `searchQueries`/`usernames`/`hashtags`). The current extension takes platform patterns from code;
   study-specific targets come from configuration elsewhere. Not a behaviour loss, but the legacy
   file made the target list explicit and per-country, and that affordance is gone.
2. **The legacy Node backend validated payload shape before writing.** Validation is now on the
   Python side (`/capture` → parser → `to_record`), which is a better boundary, but there is no
   contract test that a malformed auxiliary payload is rejected rather than stored partially.
3. **No CI coverage for the Firefox layer.** It is JavaScript and this repository's suite is
   Python; only the parsers are covered. The extension's matching and forwarding behaviour is
   reviewed by reading, not by test.
4. **`AUX_PARSERS` routing is not exercised end-to-end** in this repository's tests: the parsers are
   unit-tested, the route that selects them from a captured URL is not.

## Verification

```
pytest tests/test_issue771_legacy_harvest_contract.py   # 6 passed
```

Synthetic payloads only. No corpus data, no network call, no credential, no production change.
