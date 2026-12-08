# Finnish discovery candidates for the two thin cells (#666)

**Status: proposal for the study owner. Nothing here is registered in a manifest.** Adding a row is a
sampling decision, and the rule in `docs/AI26_STUDY_CONSOLIDATION.md` §4 is that every registration
carries a verified homepage and feed, an arena, a source family, a reason and an audit line. This file
supplies the evidence; the decision is Tomi's.

Measured need: the generated coverage block in `docs/AI26_STUDY_CONSOLIDATION.md` counts **7 Finnish
`.fi` paths out of 75 elite paths** and **7 out of 41 grassroots paths**, and the Finnish grassroots
paths that exist are institutional (labour unions, a think tank, two publications) rather than
movement-level. Those two cells are the reason #666 exists.

## Method

Probed **2026-12-08** from NooPunk with `curl` (HTTP status and content type) and `feedparser`
(entry count, newest item, `bozo` flag). A candidate is recommended only when the URL served a
parseable feed **with publication dates** and its newest item is at or after the study's publication
floor of **2026-09-01** — the same floor that retired six feeds in the manifest.

Two traps this method exists to catch:

- **A 200 on `/feed` is not a feed.** Silo AI, Reaktor and Aalto University all answer `200 text/html`
  for guessed feed URLs. Serving a page is not serving a feed, and the `content_type` is the only thing
  that tells them apart.
- **A feed without dates cannot honour a publication floor.** VTT parses cleanly and carries 50 items,
  but no `pubDate`/`updated` field, so nothing in it can be shown to fall after 2026-09-01.

## Elites — diversifying away from the single dominant institution

| Candidate | What it would add | Probe | Newest item | Verdict |
|---|---|---|---|---|
| **Demos Helsinki** — `https://www.demoshelsinki.fi/feed/` | The most policy-facing Finnish think tank on technology and governance; fills the "public intellectual / civil society" side of the elite arena, which the current frame lacks almost entirely | `200 application/rss+xml`, 12 entries, `bozo=false` | 2026-09-18 | **register** — `P2`, `arena = elites`, language `fi`. Thin but live |
| **Aiven** — `https://aiven.io/blog/feed.xml` | A Finnish-headquartered data-infrastructure firm speaking publicly about AI and data platforms: a corporate-elite voice the frame does not currently sample | `200 application/xml`, 499 entries, `bozo=false` | 2026-12-03 | **defer, or register with a query filter** — a vendor engineering firehose; 499 items of mostly non-political content would swamp the arena |
| **VTT Technical Research Centre** — `https://www.vttresearch.com/en/rss.xml` | The state research institute's AI and quantum agenda — a public-institution voice distinct from FCAI and ETLA | `200 application/rss+xml`, 50 entries, **no dates** | — | **defer to a `web_source` row** — a dated page parse can apply the floor; the feed cannot |
| **Ajatuspaja Libera** — `https://www.libera.fi/feed/` | Market-liberal think tank: the ideological counterweight to Demos Helsinki | `200 application/rss+xml`, 10 entries | 2026-02-26 | **reject for now** — newest item predates the floor, and that item announces Libera is concentrating on its summer school. An inactive publisher, not a quiet feed |
| **Silo AI**, **Reaktor**, **Aalto University**, **University of Helsinki**, **Traficom**, **Valohai** | Finnish AI firms, a university, a regulator | homepages `200 text/html`; no parseable feed at the probed paths | — | **defer** — each needs a dated page parse (`web_source`) rather than a feed row. Not a verdict on the source, a verdict on this probe |

## Grassroots — reaching past institutional labour

All four recommended rows are organisations with public roles, and the arena contract says an arena is
sampling provenance that may overlap when contextual evidence supports it. What they add is the
**creative-labour and consumer side of the AI political economy**, which the frame currently reaches
only through unions (SAK, STTK, JHL, Teollisuusliitto) and a think tank (Sitra).

| Candidate | What it would add | Probe | Newest item | Verdict |
|---|---|---|---|---|
| **Muusikkojen liitto** — `https://www.muusikkojenliitto.fi/feed/` | Musicians' union: the sharpest Finnish voice on generative AI and creative work. Its current top item is a statement on the ministry's report that Finnish law does not adequately protect against deepfakes | `200 application/rss+xml`, 12 entries | 2026-12-04 | **register** — highest-value single addition in this list |
| **Teosto** — `https://www.teosto.fi/feed/` | The collecting society for composers: copyright and AI-training questions, i.e. the political economy of training data from the rights-holder side | `200 application/rss+xml`, 10 entries | 2026-12-04 | **register** — `P2`, `arena = grassroots` *with* `arena` overlap evidence where a row addresses institutions |
| **Kuluttajaliitto** — `https://www.kuluttajaliitto.fi/feed/` | Consumer-law advocacy: automated decision-making, dark patterns and consumer harm from AI systems | `200 application/rss+xml`, 12 entries | 2026-12-01 | **register** — `P3` |
| **Luonto-Liitto** — `https://www.luontoliitto.fi/feed/` | Environmental movement: the Finnish data-centre and energy-conflict framing that the grassroots arena currently has no movement-level source for | `200 application/rss+xml`, 6 entries | 2026-12-04 | **register** — `P2`; small feed, genuine movement voice |
| **Effi ry** (digital rights), **Open Knowledge Finland** | The two most obvious Finnish digital-rights bodies | connection failed (`000`) from the audit host | — | **re-probe** — no HTTP response is not a 404; a DNS or egress problem on this host explains it, and a wrong verdict here would silently exclude the most relevant NGOs |
| **Elokapina**, **PauseAI Finland** | Climate civil disobedience; AI-pause advocacy | `200 text/html` / `404` respectively, no feed at the probed path | — | **defer** — Elokapina needs a dated page parse; `pauseai.info/fi` does not exist (404), so the Finnish PauseAI presence is not at that URL and must not be guessed |

## What to do with this list

1. Approve or reject each row. Approved rows are added to
   `configs/studies/ai26.sources.example.toml` with `arena`, `source_family`, `sampling_rationale`,
   `priority`, `language` and a `last_verified = "2026-12-08"` line, then `python
   tools/ai26_arena_coverage.py --write` regenerates the coverage block.
2. The four grassroots registrations would move the Finnish grassroots cell from 7 to 11 `.fi` paths,
   still all institutional. **They do not close the movement-level gap** — a register of Finnish
   campaigns around data centres, surveillance and democratic control is separate work, and it needs
   discovery terms from the codebook rather than a news article about one protest.
3. Effi ry and Open Knowledge Finland should be re-probed from a host with normal Finnish egress before
   any verdict is recorded.

**Not claimed here:** that these sources discuss AI often, that their material is relevant, or that any
of them represents a position. Relevance is resolved downstream; this file records only that a feed
exists, is dated, and is current.
