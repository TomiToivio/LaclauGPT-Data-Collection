# Eduskunta speeches as an AI26 source (#558)

Finnish parliamentary plenary speeches, collected from the Eduskunta quick-search API and stored as text-only
canonical records in the parliamentary arena, Finland.

## The API contract, verified live

`POST https://api.eduskunta.fi/api/v1/search/quick-search`, JSON body, **no authentication**, `200` with
`Content-Type: application/json`. Verified on 2026-12-01 with:

```json
{"query": "tekoäly", "langCode": "fi", "category": "puheenvuoro", "maxResults": 5, "startFromIndex": 0}
```

The response carries `searchMetadata` (`totalResultCount`, `actualResultCount`, `requestedResultCount`,
`startFromIndex`), `results`, and `aggs`. With `maxResults: 5` the API reported `totalResultCount: 926` and
returned five rows whose first speech was `PUH 99/2025/5/1/3` — Kaisa Garedew, 3,398 characters — matching the
fixture in the issue exactly.

Two consequences the collector is built around:

- `totalResultCount` is a live number, not a constant: it was 926 when the issue was written and is still 926
  now, but it will grow with every plenary session. Pagination therefore trusts the page it just received, not a
  stored total.
- The search is **not chronological**. A three-page sweep of 150 speeches spanned sessions 2016 … 2026 in this
  order: 2016:1, 2017:7, 2018:5, 2021:3, 2022:4, 2023:2, 2024:33, 2025:25, 2026:70. A collector that stops at
  the first old speech loses most of the corpus, so the walk goes to exhaustion and the publication window
  decides eligibility afterwards.

## What one record is

| Field | Source in the API | Note |
| --- | --- | --- |
| identity | `puheenvuoro.id` (`PUH 99/2025/5/1/3`) | the parliament's own number; the outer `results[i].id` is cross-checked and kept for audit |
| text | `puheenvuoro.puheenvuoro` | never `_highlightResult` / `_snippetResult` (markup and truncation) |
| speaker | `puhuja.henkilonro`, `etunimi`+`sukunimi`, `asema` | `asema` is often null and is stored empty rather than invented |
| group | `puhuja.eduskuntaryhma_tunnus` (`SD01~…`) | prefix mapped to the party in both languages; the raw value is preserved |
| publication time | `aloitushetki` | the speech start, UTC — not ingestion time |
| occasion | `valtiopaiva`, `valtiopaivavuosi`, `taysistuntonumero`, `poytakirjanasiankohta` | session, year, plenary, agenda item |
| matter | `asia.fi.eduskuntatunnus`, `nimeketeksti`, `asiatyyppi` | e.g. `VNS 7/2025 vp`, government futures report |
| chair | `puheenjohtajanRepliikki` | kept in `raw_metadata.chair`, **never** appended to the speech |

The identity is an `eduskunta:` URI built from the speech number. No permalink is manufactured: the API returns
identifiers, and a human-facing link is only added when one was actually observed.

## Party resolution on live data

A three-page sweep resolved every party label once both spellings were accepted (group prefix `SD01` and
speaker shorthand `sd`):

```
Social Democratic Party of Finland 38 · National Coalition Party 33 · Finns Party 26 · Centre Party 20
Green League 12 · Swedish People's Party 8 · Left Alliance 5 · Movement Now 4 · Christian Democrats 3
Parliamentary Group of the Independence Party 1
```

An unknown group stays unresolved with the raw values kept: a party is a fact about the group, not something to
infer from a name or from the speaker.

## Pagination behaviour

- The walk advances by the `actualResultCount` the page reported, and stops when the reported total is reached or
  a page comes back empty.
- A page **identical to the previous one** raises `PaginationError`: that is the signature of an endpoint
  ignoring `startFromIndex`, and looping on it would spin forever.
- A speech appearing on two *different* pages is deduplicated by its speech number — that is what an overlapping
  rescan looks like.
- `429` and `5xx` are retried with a growing delay; other `4xx` are not retried, because repeating a malformed
  request only spends the rate limit.
- A row that is not a speech, or has no speech text, is skipped rather than aborting the sweep.

## What is not implemented yet

The issue's acceptance list is much larger than collection, and this document does not claim the rest:

1. **English translation** through the existing pipeline, with Finnish evidence offsets and a retry that never
   discards the original. Records are marked `translation.state = "pending"` until then.
2. **Debate reconstruction**: fetching the matter documents and the ordered neighbouring turns through documented
   endpoints, and attaching bounded context without turning non-matching turns into study observations.
3. **DNA/SNA statement coding** (actor–concept–stance with time-bounded affiliation), and the export that lets a
   dashboard show MP, party, matter and date.
4. **Registration in the deployed source manifest** and the Laskin run through the existing scheduler, with the
   counts and caveats the issue asks to be reported.

Collection and parsing are tested offline (24 tests) against a synthetic fixture shaped like the live response,
and the live sweep above exercised the real endpoint for three pages.
