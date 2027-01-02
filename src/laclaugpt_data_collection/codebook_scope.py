"""Codebook scope: which arenas a study currently collects (issue #222).

The shared codebook (`LaclauGPT/codebooks/README.md`, format version 1) carries one activation switch:

```yaml
scope:
  arenas: [parliamentary]
  pause_other_arenas: true
```

Collection honours it here and nowhere else. A source whose `arena` is not in scope is **paused**: it is
not polled, but its configuration row, queued jobs and collected records are untouched, so resuming is a
scope edit rather than a migration.

A row with no `arena` is treated as out of scope when `pause_other_arenas` is true. That is deliberate: the
selection is a claim about the source's public role, and an unlabelled source has not made that claim.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
from collections.abc import Iterable, Mapping

import yaml

ARENAS = ("elites", "parliamentary", "grassroots")


@dataclass(frozen=True)
class CodebookScope:
    codebook_id: str
    version: str
    arenas: tuple[str, ...]
    pause_other_arenas: bool = True

    def allows(self, arena: Any) -> bool:
        if not self.pause_other_arenas:
            return True
        return str(arena or "").strip() in self.arenas


def load_scope(path: str | Path) -> CodebookScope:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    if not isinstance(data, Mapping):
        raise ValueError(f"codebook {path} must be a mapping")
    scope = data.get("scope") or {}
    if not isinstance(scope, Mapping):
        raise ValueError(f"codebook {path}: scope must be a mapping")
    arenas = scope.get("arenas")
    if arenas is None:
        arenas = list(ARENAS)
    if not isinstance(arenas, list) or not arenas:
        raise ValueError(f"codebook {path}: scope.arenas must be a non-empty list")
    unknown = [a for a in arenas if a not in ARENAS]
    if unknown:
        raise ValueError(f"codebook {path}: unknown arena(s) {unknown}")
    return CodebookScope(
        codebook_id=str(data.get("codebook_id") or ""),
        version=str(data.get("version") or ""),
        arenas=tuple(str(a) for a in arenas),
        pause_other_arenas=bool(scope.get("pause_other_arenas", True)),
    )


def partition_rows(
    rows: Iterable[Mapping[str, Any]], scope: CodebookScope | None
) -> tuple[list[Mapping[str, Any]], list[Mapping[str, Any]]]:
    """Return (active, paused). Without a scope every row is active."""
    if scope is None:
        return list(rows), []
    active: list[Mapping[str, Any]] = []
    paused: list[Mapping[str, Any]] = []
    for row in rows:
        (active if scope.allows(row.get("arena")) else paused).append(row)
    return active, paused


def summary(scope: CodebookScope | None, *, active: int, paused: int) -> dict[str, Any] | None:
    if scope is None:
        return None
    return {
        "codebook_id": scope.codebook_id,
        "version": scope.version,
        "active_arenas": list(scope.arenas),
        "pause_other_arenas": scope.pause_other_arenas,
        "active_sources": active,
        "paused_sources": paused,
    }
