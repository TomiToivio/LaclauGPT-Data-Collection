# Code and Markdown inventory — Data-Collection (issue #819)

Snapshot 2027-01-02 on `origin/main`; measured with `git ls-tree` and an `ast` pass over `src/`.
The #819 acceptance criteria ask for the inventory; this is the recorded version, with the
remaining gaps stated rather than filled in.

## Files by area

Totals: **792 files — 550 Python, 143 Markdown**.

| Area | Files | Markdown |
| --- | --- | --- |
| `tests/` | 345 | – |
| `src/` | 131 | – |
| `docs/` | 128 | 128 |
| `scripts/` | 83 | 1 |
| `configs/` | 26 | – |
| `collection/` | 21 | 2 |
| `tools/` | 16 | – |
| `browser/` | 13 | 3 |
| `schemas/` | 6 | – |
| `examples/` | 3 | 1 |
| `skills/` | 3 | 3 |
| `.github/` | 2 | – |

`docs/`: 125 entries at the root, 119 of them Markdown; six subfolders (`agents/`, `ai26/`,
`harvest/`, `installation/`, `reports/`, `sources/`) hold the remaining 9 Markdown pages.

## Largest functions in `src/` (`ast`: lines / branches)

| Function | Lines | Branches |
| --- | --- | --- |
| `ai26_laskin_runner.py::run_phase1_laskin` | 430 | 55 |
| `plugins.py::default_registry` | 281 | 7 |
| `ethnography_session.py::request` | 250 | 39 |
| `ai26_laskin_runner.py::_records_for_job` | 212 | 50 |
| `corpus_audit.py::audit_records` | 207 | 23 |
| `server_runner.py::run_phase1_rss` | 174 | 29 |
| `kg.py::project_record` | 162 | 23 |
| `web_fetch.py::fetch_web_child` | 157 | 23 |
| `capture_server.py::_process_capture` | 156 | 26 |
| `cli.py::_build_parser` | 146 | 0 |
| `ai26_laskin_runner.py::main` | 139 | 4 |
| `models.py::__init__` | 133 | 47 |

`run_phase1_laskin` is the single largest body in the repository and the first candidate for a
readability split; the simplification commits in PR #824 (`_safe_str` in `collectors/arxiv.py`
and `collectors/rss.py`) are the first code step of this tracker.

## Entry points and triage state

- **Read order:** [`README.md`](../README.md) — *Where the code lives* (source-to-collector map,
  generated from the code), *Follow one record* (the scientific path); [`docs/RESEARCHER_WALKTHROUGH.md`](../docs/RESEARCHER_WALKTHROUGH.md);
  the runnable offline example [`examples/synthetic_walkthrough/`](../examples/synthetic_walkthrough/README.md)
  (added in PR #822) and `tools/walkthrough_synthetic_record.py`; [`AGENTS.md`](../AGENTS.md) (the
  shared standards floor, hub #421); [`docs/PRIVACY.md`](../docs/PRIVACY.md) (required before any
  fixture or source).
- **Markdown triage:** `docs/DOCS_CONSOLIDATION_PLAN.md` (PR #824) holds the survey of the docs
  tree and proposed groupings; the per-file keep/revise/combine/retire decision is **not yet
  applied**, and archival material (EP24/FI27/BRAZIL26/HU26 notes) is respected rather than
  rewritten. The docs tree is 128 Markdown files in all (119 at the root, 9 in six subfolders).

## Gaps

- Apply the docs consolidation plan (doc-only PRs) → still open.
- Largest functions (`run_phase1_laskin`, `ethnography_session.request`, `_records_for_job`,
  `audit_records`, `run_phase1_rss`) → readability splits still open.
- `docs/CODE_AND_MARKDOWN_INVENTORY.md` (this file) is a snapshot; update it when a step lands.
