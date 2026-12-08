# Finnish party, movement and elite sources — what is verified, what is missing

Working note for [#651](https://github.com/TomiToivio/LaclauGPT-Data-Collection/issues/651),
2026-12-08. Everything here was read from the organisation's own site or the Wikimedia API on that
date. A handle that could not be read is listed as missing rather than guessed: a wrong handle
collects a different person's posts, and nothing in the pipeline would flag it.

## Arena rule (owner decision, 2026-12-08)

| Arena | Who | Note |
|---|---|---|
| parliamentary | parties, MPs, ministers, officials, journalists, researchers — **in a public role** | an account's arena is sampling provenance, never an ideology |
| grassroots | everyone commenting on politics **without** such a role; movement and civil-society organisations; protest participants | participants are anonymised; organisations may be sampled as organisations |
| elites | AI researchers, AI-industry voices, intellectuals | global by default; Finnish members added only from institutional pages |

Scope: all political issues from Finland; from other countries, only AI material.

## Parties — verified feeds and accounts (2026-12-08)

| Party | RSS (items seen) | X | Instagram | TikTok |
|---|---|---|---|---|
| Perussuomalaiset | — (no feed at probed paths) | `persut` | `perussuomalaiset.rp` | `@perussuomalaiset.rp` |
| SDP | `sdp.fi/feed/` (10) | — (not on the site) | `sosialidemokraatit` | `@sosialidemokraatit` |
| Kokoomus | `kokoomus.fi/feed/` (10) | `kokoomus` | `kokoomus` | — |
| Keskusta | — | `keskusta` | `suomenkeskusta` | `@suomenkeskustarp` |
| Vihreät | `vihreat.fi/feed/` (10) | — | `vihreat` | `@vihreat.fi` |
| Vasemmistoliitto | `vasemmisto.fi/feed/` (10) | — | `vasemmisto` | `@vasemmistoliitto` |
| RKP / SFP | `rkp.fi/feed/` (50) | `ir_rkp` (owner-supplied) | `sfprkp` | `@sfprkp` |
| KD | — | `KDpuolue` | `kristillisdemokraatit` | — |
| Liike Nyt | — | — | `liikenyt` | — |

Named individuals in a public role added on the owner's instruction: `Halla_aho` (Speaker, MP),
`SariEssayah` (KD chair, minister).

## Movement and civil-society organisations — verified

| Organisation | Feed (items) | X | Instagram | TikTok |
|---|---|---|---|---|
| Vasemmistonuoret | `vasemmistonuoret.fi/feed/` (9) | — | `vasemmistonuoret` | `@vasemmistonuoretofficial` |
| Sinimusta liike | `sinimustaliike.fi/feed/` (10) | `SinimustaLiike` | — | `@sinimusta.liike` |
| SAK | `sak.fi/feed/` (10) | `duunarit` | `sakliitot` | `@sakliitot` |
| JHL | `jhl.fi/feed/` (12) | `JHLry` | `jhlry` | `@ammattiliitto.jhl` |
| Akava | — | — | `akavary` | — |
| Elokapina | — | — | `Elokapina` | — |
| Amnesty Finland | `amnesty.fi/feed/` (10) | `AmnestyFinland` | `amnestyfinland` | — |
| Luonnonsuojeluliitto | `sll.fi/feed/` (3) | `luonnonsuojelu` | `luonnonsuojeluliitto` | — |

Sinimusta liike sits in **grassroots**: it is a registered party without parliamentary seats, so its
placement records representation, not sympathy.

## Party metadata (Wikimedia API, 2026-12-08) — context, not evidence

Wikipedia describes the parties as: PS national-conservative and value-conservative; SDP social
democratic; Kokoomus centre-right and EU-positive; Keskusta centrist social-liberal; Vihreät
social-liberal, environment-focused; Vasemmistoliitto left-wing, aiming at democratic socialism;
RKP liberal, representing the Swedish-speaking population; KD centre-right Christian democratic;
Liike Nyt centre-right, registered in 2019.

**These labels are not corpus evidence and must never become a codebook value.** They are useful for
one thing: describing, in a methods appendix, what an average reader would bring to the material.
Party positions in this study are inferred from what parties *publish*, never from what an
encyclopaedia calls them.

## Candidate lists (2027 parliamentary elections)

- **Vasemmistoliitto** publishes a 2027 gallery: `vasemmisto.fi/vaalit-2027/ehdokasgalleria/` —
  277 candidate-styled blocks and 119 links in the served HTML, paginated; person pages follow
  `/henkilot/<name>-ehdokas/`. **Pagination was not followed to the end in this pass**, and the
  gallery cards do not carry social handles, so each candidate page has to be read.
- **No other party** published a 2027 candidate gallery at 2026-12-08; nominations open later. The
  party pages are listed in `configs/studies/ai26.fi-parties.example.yaml` for re-checking.

## Gaps, recorded rather than filled

1. X handles for SDP, Vihreät, Vasemmistoliitto, Liike Nyt were not on their sites.
2. TikTok for Kokoomus, Keskusta (site shows `@suomenkeskustarp` — that *is* the party), KD, Liike Nyt,
   Perussuomalaiset (owner-supplied handle added).
3. Perussuomalaiset, Keskusta, KD and Liike Nyt publish no feed at the probed paths.
4. **Finnish AI elite accounts are empty.** Most Finnish AI researchers publish institutionally; the
   group is deliberately left empty rather than populated with plausible names.
5. No party programme documents are ingested yet, though the party pages are recorded.

## Discovery rules

Hashtags and queries are discovery, not evidence. A hit says a post is about the theme; it never says
the post is populist, and never says the account holds a position. Query results are recorded with
`method = public_search`, and their arena follows the account's public role, not the query.

## Protest events and movement sources (2026-12-08)

| Source | Feed | Accounts | Role |
|---|---|---|---|
| 612 march | none (page only) | none | annual nationalist march, 6 December; sampled as an event |
| Varisverkosto | `varisverkosto.com/feed/` (10) | — | anti-fascist monitoring / counter-mobilisation |
| Suomen Sisu | `suomensisu.fi/feed/` (10) | X `SuomenSisu`, IG `suomensisu` | nationalist mobilisation |
| Seta | `seta.fi/feed/` (10) | IG `seta_ry` | rights mobilisation, the target of "gender" mobilisation |
| Elokapina | none | IG `Elokapina` | climate mobilisation |
| Kansalaisareena | `kansalaisareena.fi/feed/` (9) | X `kansalaisareena`, IG `kansalaisareena` | civic-organisation umbrella |

Two rules are recorded with the sources rather than left to memory: an event page is a sampling frame for
announcements and framings and never evidence of crowd size, and both sides of a confrontation are
sampled — or the imbalance is stated as a design choice.

## Global parliamentary arena (AI-active only)

Inclusion rule: parliamentary office **and** AI activity documented in one line. Handles verified from
Wikidata entity data on 2026-12-08 (properties P2002 X, P2003 Instagram, P7085 TikTok), never guessed.

| Actor | Office | AI basis | Accounts |
|---|---|---|---|
| Brando Benifei | MEP | co-rapporteur, EU AI Act | X `brandobenifei`, IG `brandobenifei` |
| Bernie Sanders | US Senate | AI and platform regulation | X `BernieSanders` (office: `SenSanders`), IG `berniesanders` |
| Todd Young | US Senate | AI legislation and caucus work | X `SenToddYoung`, IG `sentoddyoung` |
| Peter Kyle | UK MP | digital/AI portfolio (DSIT) | X `peterkyle`, IG `peterkylemp` |
| Chi Onwurah | UK MP | shadow digital/science brief | X `ChiOnwurah` |
| Alexandra van Huffelen | NL | digitalisation portfolio, AI policy | X `avhuffelen` |

**One handle needs the owner's confirmation.** The owner supplied `tiktok.com/@sensanders`; Wikidata
records TikTok as `bernie` and `sensanders` as an Instagram handle, so the supplied link may be the
Instagram name applied to TikTok. Only the Wikidata-verified TikTok handle is collected until that is
settled — a wrong handle would silently collect a different account's videos.

Accounts that could not be verified from this host: the European Parliament's MEP pages return 403 to
this machine, so Wikidata — not the institution — is the provenance for the EP actors.

**SUMUD (Palestine solidarity, `sumud.fi/fi`)** is registered as a **web source**: the site publishes no
RSS at any probed path (`/fi/feed`, `/rss`, `/fi/rss.xml`, `/api/rss` all 404), so its campaign
(`/fi/kampanjat`), publication (`/fi/julkaisut`) and event (`/fi/tapahtumat`) listings are the sampling
frame. Instagram `sumud.fi` is in the account list; Facebook exists but is not a collected platform.

## All-topic protest sweep (owner rule: regardless of cause)

The rule is now written into the config: a group enters by being a Finnish protest or movement
organisation, not by being sympathetic, important or on-topic. Every feed below returned dated items
when registered on 2026-12-08.

| Topic | Organisations | Feed |
|---|---|---|
| Animal rights | Oikeutta eläimille, Animalia | both (10 items each) |
| Human rights | Ihmisoikeusliitto, Amnesty Finland | both |
| Peace | Sadankomitea | 10 |
| Disability rights | Kynnys | 10 |
| Feminist | Naisasialiitto Unioni | 10 |
| Trans rights | Trasek, Seta | both |
| Students | SYL | 10 |
| Climate | Ilmastofoorumi, Elokapina, Greenpeace Suomi | Ilmastofoorumi only (10); the other two publish accounts, not feeds |
| Anti-poverty | EAPN Finland | 10 |
| Labour | SAK, JHL, PAM, Tehy, OAJ, Akava | five feeds (25, 12, 25, 10, 25) |
| Nationalist | Suomen Sisu, Sinimusta liike | both |
| Counter-mobilisation | Varisverkosto | 10 |
| Civic umbrella | Kansalaisareena | 9 |

**Not collected, with the reason:** `ps-nuoret.fi` returned 0 bytes to this host (unverified, so not
added), and `rauhanpuolustajat.fi` returns an empty shell with no feed. Greenpeace Suomi has no feed at
the probed paths; its Instagram and TikTok are in the account list instead.

Suomen Sisu was already registered (`suomen_sisu_feed`); the `www.` variant the owner supplied serves the
same 10-item feed.
