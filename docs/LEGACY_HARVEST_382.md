# Legacy harvest audit #382

Source revision: `e7b819574d1b93e0a7db2dfeadcfeb1457598a30`. Destination baseline: `c01b34afdf57eeea5c52738d87fade1db29a8a21`. Both repositories: CC0 1.0 Universal. Source attribution: Tomi Toivio / LaclauGPT. This is a bounded first-pass audit, not a claim of full behavioral equivalence or production validation.

| Legacy source | Destination / disposition |
|---|---|
| Firefox/background.js | Existing collectors/platforms/tiktok.py and tiktok_extras.py; auxiliary comments/users/challenges explicitly credited to legacy source |
| Firefox/content.js | Historical automatic navigation; do not copy old autonomous loops; existing browser and opt-in capture infrastructure supersedes it |
| Node/index.js | Superseded by typed Python capture and storage; do not create second SQLite server |
| eslint.config.js | Historical tooling, not runtime functionality |
| Firefox/manifest.json | Active browser manifests supersede legacy permissions |
| Existing docs/COLLECTOR_MIGRATION.md | Prior migration map confirms backend and browser decisions; current deployment policy overrides older local-first wording |

No live data access, deployment or new collection. Remaining behavioral regression checks and CI must be reviewed before closure. Preserve historical URLs and do not write legacy code.

AI (愛) - Don't Collapse The Wave Function!
