# Daily collection reports

One file per day: `YYYY-MM-DD.md`. The continuous-collection monitoring job
(issue #614) owns the first section of each day; other agents and manual work may
append clearly-labelled sections. Never rewrite another author's section, and keep
both sides on a rebase conflict.

Each daily file is a measured ledger, not a narrative:

- **Collection health** — `tools/collection_health.py` output (records per project,
  last-24h arrivals, newest capture per platform, unit/timer state, capture backends).
- **Source coverage** — which enabled sources answered, which are dead, what changed.
- **Trends and signals** — discourse movements visible in the collected sample and in
  mainstream coverage, clearly separated from measurement.
- **Papers** — new AI26/FI27-relevant scientific literature.
- **Issues opened** — problems that could not be fixed by collecting, with numbers.

## Reports

<!-- newest first; the monitoring job prepends its line here -->
- [2026-12-06](2026-12-06.md) — FI27 collection enabled on NooPunk, AI26/FI27 wired to the shared sink, first daily monitor
