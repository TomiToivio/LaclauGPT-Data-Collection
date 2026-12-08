

**Publication policy (2026-12-08): The former phases 1–4 are retired and irrelevant to current planning.** Tomi owns four separate manuscripts, listed in [publication plan](https://github.com/TomiToivio/LaclauGPT/blob/main/docs/PUBLICATION_PLAN.md): the [AI26 project plan](https://github.com/TomiToivio/LaclauGPT/blob/main/LaclauGPT_Ideological_Contestation_Over_AI.md) (the only dated deadline), the AC/DT discourse engine, the AC/DT assemblages-and-graphs extension, and the AI26 preliminary results. They are separate publications, not sequential phases. Do not plan, prioritize or organize current research by phase. Existing phase-labelled documents and identifiers are historical or compatibility material only. Collection, Analysis and Visualization evolve continuously on `main`; preserve scientific, privacy, provenance and module-boundary constraints.

**The manuscripts:** the four separate, Tomi-owned publications are listed in [publication plan](https://github.com/TomiToivio/LaclauGPT/blob/main/docs/PUBLICATION_PLAN.md). Only the AI26 project plan has a dated deadline (31 December 2026); the AC/DT drafts and preliminary-results paper are TBD. All four are read-only for agents on every branch; Tomi alone writes them. Do not edit, regenerate, merge proposals into, or otherwise change a manuscript without explicit authorization for the exact edit. Put evidence-backed suggestions in [research/drafts/](https://github.com/TomiToivio/LaclauGPT/tree/main/research/drafts); proposals are not adopted merely by merging them.

# CLAUDE.md

**Branch policy:** `main` is active development; use `issue-<n>` from `main` and reviewed PRs targeting `main`. Historical phase branches remain archival, not synchronized.

Claude Code must follow `AGENTS.md` as the canonical repository contract.

Before changing runtime paths or data handling, also read `docs/RUNTIME_DATA.md` and `docs/PRIVACY.md`.

For work on the legacy core and the incremental pipeline:

- inspect `laclaugpt/` first;
- preserve legacy-core behaviour;
- treat every `TOMI-LOCKED` marker as immutable unless Tomi explicitly authorizes that exact change;
- implement only one explicitly requested capability at a time;
- prefer wrappers/adapters around the legacy core over rewrites;
- treat existing `src/` code as a reference/source of functionality, not automatically as the canonical architecture;
- target MongoDB + Redis + CSC Allas for new pipeline infrastructure;
- do not add alternate local-only storage/deployment architectures unless explicitly requested;
- stop when the requested restoration step is complete.

Run the repository's public-tree check, lint/type checks, and tests before merging.

## TOMI-LOCKED

Anything marked `TOMI-LOCKED` is a human-controlled invariant.

Agents MUST NOT modify, refactor, rename, migrate, remove, reinterpret, or change the semantics of a TOMI-LOCKED element.

This includes indirect changes whose effect would alter a locked interface, data format, workflow, behavior, assumption, prompt, schema, configuration, or documented contract.

When an agent encounters `TOMI-LOCKED`:

1. Preserve the marked element exactly unless Tomi's current instruction explicitly authorizes changing that specific locked element.
2. Do not bypass the lock through dependent code, schemas, serializers, migrations, tests, prompts, documentation, interfaces, configuration, or compatibility layers.
3. Do not remove the `TOMI-LOCKED` marker during cleanup, refactoring, migration, modernization, or documentation work.
4. Broad instructions such as "refactor", "modernize", "fix everything", "make CI green", "update the pipeline", or similar do NOT override a lock.
5. If a requested task conflicts with a locked element, preserve the lock, complete any non-conflicting work that is safe to do, and clearly report the conflict.
6. If Tomi explicitly authorizes a change to a specific locked element, that element may be changed, but the `TOMI-LOCKED` marker remains unless Tomi explicitly asks to remove the lock itself.

Only explicit authorization from Tomi for the specific locked element overrides the lock.

Marker examples:

```python
# TOMI-LOCKED
# Do not modify without explicit approval from Tomi.
```

```markdown
<!-- TOMI-LOCKED -->
```

```yaml
# TOMI-LOCKED
```

The marker is intentionally grep-friendly:

```bash
grep -R "TOMI-LOCKED" .
```

## Main-first branch policy (2026-12-07; owner directive)

- `main` is the active development/integration branch. Start each tracked task from current `main` on the shared repository-local branch `issue-<n>`; push and open a reviewed PR targeting `main`. Retarget existing active issue PRs from former development branches when appropriate; preserve their history and review requirements.
- `develop` and `development` are retired integration branches; preserve history, do not advance or synchronize them. Historical phase/legacy branches remain untouched.
- Reserve `stable` for a future tested release explicitly approved by Tomi. Until then use pinned validated commits/releases for production; do not treat current `main` as a stable release or automatically deploy it. No stable branch creation until validation and approval.
- Preserve privacy, scientific methodology, TOMI-LOCKED, manuscript ownership, module boundaries, CI and review gates. No force pushes, automatic unreviewed issue merges or branch deletions. This policy supersedes earlier conflicting branch instructions only.

