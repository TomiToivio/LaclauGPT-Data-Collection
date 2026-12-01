

**Publication policy (2026-11-30): The former phases 1–4 are retired and irrelevant to current planning.** Tomi will write a new manuscript soon, potentially combining theory, methodology and preliminary results formerly assigned to phases 1–3. Do not plan, prioritize or organize current research by phase. Existing phase-labelled documents and identifiers are historical or compatibility material only. Collection, Analysis and Visualization evolve continuously on `develop`, with validated releases on `main`; preserve scientific, privacy, provenance and module-boundary constraints.

**The paper:** [PAPER_DRAFT.md](https://github.com/TomiToivio/LaclauGPT/blob/main/PAPER_DRAFT.md) is Tomi Toivio's **latest draft and the only current version of the paper**. It is read-only for agents on every branch; Tomi alone rewrites it. Do not edit, regenerate, merge proposals into, or otherwise change the manuscript without explicit authorization for the exact edit. Put evidence-backed suggestions in [research/drafts/](https://github.com/TomiToivio/LaclauGPT/tree/main/research/drafts); proposals are not adopted merely by merging them.

# CLAUDE.md

**Branch policy:** `main` is stable production; branch from `develop` and target `develop` with reviewed feature/fix PRs. Historical phase branches remain archival, not synchronized.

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

## Stable main and development workflow (2026-12-01)

- `main` is the stable production and scientific release branch, not a routine development target. Use tested releases or pinned commits for reproducible research.
- `develop` is the shared integration branch. Start each issue on a short-lived `feature/issue-<n>-<slug>` or `fix/issue-<n>-<slug>` branch from current `develop`. Open PRs against `develop`, not `main`.
- Agents must not commit directly to `main`, merge their own PRs without human review, or force-push shared branches. Run the existing quality gates and relevant integration tests before requesting review.
- Promote a validated `develop` snapshot to `main` through a reviewed release PR only with Tomi's approval. Verify cross-module compatibility, data migrations, and end-to-end operation; record the release tag or commit.
- An urgent production hotfix may branch from `main` only with Tomi's explicit approval; review and test it, merge through a PR, and incorporate the fix back into `develop`.
- Production Laskin, Roihu and Jeeves deployments use stable `main` or a pinned validated release. Test development builds in isolated checkouts and test datasets; never disrupt active jobs or silently change production.
- Historical branches are archival, not development or synchronization targets. The current manuscript ownership and all privacy, provenance and TOMI-LOCKED rules remain unchanged.
