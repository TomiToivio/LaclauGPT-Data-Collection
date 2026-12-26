> **RETIRED (2026-12-26, issue #542).** FI27 was merged into AI26 on 2026-12-08; the
> `data/config/fi27-noopunk.env` runtime env is retired (renamed `.retired-*`).
> New collection uses the AI26 env (`data/config/ai26-localhost.env`); the submit
> CLI now refuses `LACLAUGPT_PROJECT_ID=fi27` instead of writing to `fi27__records`.

# FI27 collection on NooPunk (#614)

FI27 is the **permanent Finnish political-communication collection**. It is not a
dataset that stops after the 2027 parliamentary election: election periods are
context, the collection is open-ended (window to 2030-12-31 in the study config).

This runbook describes the deployment that exists today. It adds no study-specific
fork: FI27 reuses the generic RSS worker, the generic capture server and the generic
distributed handoff, with FI27's own private configuration and its own project
namespace.

```text
FI27 (NooPunk)                                  shared sink
  fi27-noopunk-collect.timer   :05/:35  ──►  laclaugpt-server-rss  ──►  MongoDB laclaugpt.fi27__records
  fi27-eduskunta.timer         00/6:20  ──►  fi27_eduskunta_cycle ──►  MongoDB laclaugpt.fi27__records
  fi27-capture.service         :8766    ──►  local capture store
  fi27-browser-sync.timer      :08/23/38/53 ─►  distributed-sync  ──►  MongoDB laclaugpt.fi27__records

AI26 (same host, separate surface)
  ai26-capture.service         :8765    ──►  AI26 mirror        ──►  MongoDB laclaugpt.ai26__records
AI26 non-browser stays on Laskin (hourly :10).
```

Port 8765 belongs to AI26 and port 8766 to FI27 on purpose: one study's browser
crash or restart cannot take the other study's capture path with it. Within FI27 the
RSS cycle and the browser path are independent services for the same reason.

## Files

| file | role | tracked? |
| --- | --- | --- |
| `configs/studies/fi27.example.yaml` | public reference study config (official accounts only) | public |
| `configs/studies/fi27.collection-codebook.yaml` | sampling taxonomy: actor categories, source families, discovery terms | public |
| `configs/studies/fi27.sources.example.toml` | public source plan with per-row verification dates | public |
| `<private-config-root>/fi27/fi27.private.yaml` | the config the collector actually loads | private |
| `<private-config-root>/fi27/fi27.sources.toml` | operational manifest | private |
| `<private-config-root>/fi27/ACCOUNT_WATCHLIST.md` | account inventory: platform, handle, verification source, date, gaps | private |
| `data/config/fi27-noopunk.env` | runtime env (shared MongoDB/Redis, project id `fi27`) | private (gitignored) |
| `scripts/run_fi27_noopunk_collect.sh` | the bounded RSS cycle wrapper | public |
| `scripts/run_fi27_eduskunta_collect.sh` | the bounded parliamentary (Eduskunta) cycle wrapper | public |
| `tools/collection_health.py` | measured health report for AI26 **and** FI27 | public |

## Install (already done on NooPunk; repeat on a new node)

```bash
cd <repo>
python -m venv .venv && . .venv/bin/activate
pip install -e '.[distributed,feeds]'
# private configuration
cp configs/studies/fi27.example.yaml <private-config-root>/fi27/fi27.private.yaml
cp configs/studies/fi27.sources.example.toml <private-config-root>/fi27/fi27.sources.toml
# runtime env: copy an existing working env file and change the identity keys
#   LACLAUGPT_PROJECT_ID=fi27
#   LACLAUGPT_STUDY_CONFIG=<private-config-root>/fi27/fi27.private.yaml
#   LACLAUGPT_SOURCE_MANIFEST=<private-config-root>/fi27/fi27.sources.toml
#   LACLAUGPT_DATA_ROOT=./data/fi27
#   LACLAUGPT_BROWSER_PORT=8766
chmod 600 data/config/fi27-noopunk.env
```

The env file is shell syntax: **quote values containing `&`** (`authSource` in a MongoDB
URI), or `set -a; . file` breaks.

## Run one cycle by hand

```bash
bash scripts/run_fi27_noopunk_collect.sh          # JSON summary on stdout
systemctl --user start fi27-noopunk-collect.service
journalctl --user -u fi27-noopunk-collect.service -n 30
```

A good cycle prints `"status": "ok"` (or `partial`), `records_synced` > 0 and
`"mongodb_collection": "fi27__records"`. `records_new` is corpus growth;
`records_updated` is a re-upsert of an already-collected item and is **not** growth.

## Parliamentary half (Eduskunta)

Plenary speech is first-party political communication that no feed publishes, so FI27
runs the existing Eduskunta quick-search collector on a six-hour timer
(`fi27-eduskunta.timer`, `:20` past 00/06/12/18). Each cycle queries three of the
codebook's Finnish discovery terms in rotation (stateless, so a restarted timer cannot
starve a term), scans at most three pages per query, and writes only speeches at or
after the study window start that the shared store does not already hold.

```bash
bash scripts/run_fi27_eduskunta_collect.sh        # JSON summary on stdout
systemctl --user start fi27-eduskunta.service
journalctl --user -u fi27-eduskunta.service -n 30
```

**Measured 2026-12-06:** the newest speech in the open API's search index is
`2026-10-15`; the FI27 window starts `2026-12-01`, so the cycle correctly writes **0**
records and reports `skipped_before_window`. That is an upstream index lag, not a broken
adapter — the write path was verified end-to-end against real API content into a scratch
namespace (4 speeches, `source_type=parliamentary_speech`, `arena=parliamentary`). A
backfill from an earlier floor is a sampling decision and is therefore an explicit
`--floor YYYY-MM-DD` on the command line, never a default.

## Browser half

The capture backend serves `/status`, `/tour` and `/capture` on loopback:

```bash
curl -s http://127.0.0.1:8766/status   # study, active, captures, distributed
curl -s http://127.0.0.1:8766/tour     # one row per configured account URL
```

Firefox posts to it from a profile dedicated to FI27. The extension tours the
configured accounts on its own (one account every 5 minutes, ten scrolls per visit), so
"continuous capture" is the extension running in a logged-in profile, not a long-lived
script. `data/fi27-browser/` holds the local capture store; the sync timer hands those
records to the shared sink.

**A capture of 0 is a real, reportable state.** The backend can be perfectly healthy
while no browser session is posting: check `captures` in `/status`, not the port.

## Verification rule for sources

An account or feed enters FI27 only if the actor's own official page (or the outlet's own
documented feed URL) verifies it. Record the page, the date and the observed item count.
Never guess a handle, never collect a private account, and never add an X handle from a
third-party list. A feed that answers 200 with zero items is disabled with the
measurement recorded — an empty channel is a gap, not coverage.

## Failure modes seen in production

| symptom | meaning | action |
| --- | --- | --- |
| `distributed collection requires LACLAUGPT_RUN_ID` | the caller did not set provenance | the wrapper and units generate one per invocation |
| `Laskin runtime verification failed closed: import … outside this checkout` | a stray checkout shadowed the venv's import path | remove the stray path, reinstall the venv, re-run |
| `/status` `distributed.enabled=false` | profile is local-only, captures never leave the host | point the env at the shared sink |
| `captures=0` for hours | no browser session is posting | check the Firefox profile and the extension |
