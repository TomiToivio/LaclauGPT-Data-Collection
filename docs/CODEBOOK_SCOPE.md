# Codebook scope: activating the parliamentary arena and pausing the rest (#222)

The shared codebook (`LaclauGPT/codebooks/`) carries one switch:

```yaml
scope:
  arenas: [parliamentary]
  pause_other_arenas: true
```

Collection honours it in `src/laclaugpt_data_collection/codebook_scope.py` and nowhere else.

## How to activate

```bash
LACLAUGPT_CODEBOOK=/mnt/workspace/LaclauGPT/codebooks/ai26/ai26.v3.yaml \
  bash scripts/run_ai26_laskin_collect.sh
```

or pass `--codebook /path/to/ai26.v3.yaml` to `laclaugpt-ai26-laskin`. Without the flag, collection behaves
exactly as before — the scope is opt-in, so an older deployment is unaffected.

When a codebook is supplied:

- **non-browser jobs** (web sources, Bluesky/Mastodon accounts, scholarly queries) whose `arena` is not in
  `scope.arenas` are not claimed;
- **RSS/Atom feeds** whose `arena` is not in scope are dropped from the feed window before polling;
- the cycle summary gains `codebook_scope: {codebook_id, version, active_arenas, pause_other_arenas,
  active_sources, paused_sources}` so the paused count is visible in the log, not inferred.

A row with **no `arena`** is treated as out of scope while `pause_other_arenas` is true. The selection is a
claim about the source's public role; an unlabelled source has not made that claim.

## What "paused" means

Nothing is deleted or rewritten:

- the manifest row stays in `ai26.sources.toml` (no `enabled = false` edit, no branch, no migration);
- its already-collected records stay in `ai26__records`;
- any queued work stays queued;
- only polling stops.

## How to resume

Remove the arena from `scope.arenas`, or set `pause_other_arenas: false`, and redeploy the codebook file.
The next cycle picks the sources up again with the same configuration row and the same history. Resuming is
a codebook edit; it is not a migration and needs no code change.

## Verifying the selection

One in-scope and one paused source, from a single cycle:

```bash
jq '.codebook_scope, .rss_feed_window.polled' cycle.json
jq '[.source_outcomes[] | {name, arena: (.arena // "?")}]' cycle.json
```

The expected shape: `active_arenas: ["parliamentary"]`, `paused_sources > 0`, and no polled feed whose
arena is `elites` or `grassroots`.

## Backlog rule

Analysis applies the same `scope.arenas` to queued and backlog records; Collection does not retro-filter
what it already stored. A record collected before the scope change keeps its arena and its place in the
corpus — the selection changes what is collected next, not what was collected then.
