"""Configured AI26 coverage by arena, generated from the source manifest (#666).

The acceptance criterion for #666 asks for "a coverage matrix ... [that demonstrates] Finnish
prioritization within all three global arenas". Until now that matrix was a hand-written table in
``docs/AI26_STUDY_CONSOLIDATION.md``, derived by reading the configuration and therefore able to
drift from it silently.

This module measures the frame instead: one row of the manifest is one *configured sampling path*,
and the matrix counts them per arena. It deliberately does **not** claim yield — how many records a
row actually produced is a runtime measurement (``tools/collection_health.py``,
``scripts/audit_ai26_source_frame_474_475.py``); a configured row is an intention, not a result.

Two properties are recorded because the study needs them separate:

* **fi-host** — the row is served from a Finnish domain (``.fi``). This is a property of the URL, not
  an inference about the content, the speaker or the arena.
* **declared language** — the row's own ``language`` key, recorded with ``language_method =
  source_metadata`` by the collector. A declared stratum stays separable from a detected one, so it
  is counted here rather than merged into the fi-host column.

Hard findings (duplicate identity, missing or unknown arena, disabled row without a reason) fail
``--check-strict``. They are sampling-hygiene faults, not research disagreements: two rows polling
the same URL overstate distinct sources, and an arena the codebook does not define cannot be
interpreted downstream.
"""

from __future__ import annotations

import argparse
import collections
import sys
import tomllib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml

#: Manifest tables and the key that identifies a row's collection target, in display order.
TABLES: tuple[tuple[str, str, str], ...] = (
    ("feed", "feed_url", "RSS/Atom feed"),
    ("web_source", "homepage", "web page"),
    ("x_account", "handle", "X account"),
    ("bluesky_account", "profile_url", "Bluesky account"),
    ("mastodon_account", "acct", "Mastodon account"),
    ("youtube_source", "name", "YouTube source"),
    ("scholarly_query", "query", "scholarly query"),
)

REPO_ROOT = Path(__file__).resolve().parents[2]

DEFAULT_MANIFEST = REPO_ROOT / "configs/studies/ai26.sources.example.toml"
DEFAULT_CODEBOOK = REPO_ROOT / "configs/studies/ai26.collection-codebook.yaml"
DEFAULT_DOC = REPO_ROOT / "docs/AI26_STUDY_CONSOLIDATION.md"

BLOCK_BEGIN = "<!-- ai26-arena-coverage:begin -->"
BLOCK_END = "<!-- ai26-arena-coverage:end -->"

#: Language codes the manifest may declare. Anything else is a typing mistake, not a new stratum.
DECLARABLE_LANGUAGES = frozenset({"fi", "sv", "en"})


@dataclass(frozen=True)
class SourceRow:
    """One configured sampling path, as the manifest declares it."""

    table: str
    source_class: str
    name: str
    arena: str
    source_family: str
    priority: str
    enabled: bool
    language: str
    target: str
    host: str
    inactive_reason: str

    @property
    def fi_host(self) -> bool:
        """Whether the row is served from a Finnish domain.

        A property of the URL only. It says nothing about the language of the material, and it is
        never used to infer an actor's arena or ideology.
        """
        return self.host == "fi" or self.host.endswith(".fi")

    @property
    def identity(self) -> tuple[str, str]:
        """What makes two rows the same sampling path: the table and the collection target."""
        return (self.table, (self.target or self.name).casefold())


@dataclass(frozen=True)
class Finding:
    """A sampling-hygiene fault in the frame. ``hard`` findings fail ``--check-strict``."""

    code: str
    hard: bool
    rows: tuple[str, ...]
    message: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "hard": self.hard,
            "rows": list(self.rows),
            "message": self.message,
        }


def display_path(path: Path) -> str:
    """Repo-relative when possible, so the generated block is identical on every machine."""
    try:
        return path.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def _host_of(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").casefold()
    except ValueError:
        return ""


def load_frame(manifest: Path) -> list[SourceRow]:
    """Read the manifest into rows. Unknown tables are ignored, not guessed at."""
    data = tomllib.loads(manifest.read_text(encoding="utf-8"))
    rows: list[SourceRow] = []
    for table, target_key, source_class in TABLES:
        for entry in data.get(table, []) or []:
            target = str(entry.get(target_key) or "")
            # ``active`` is the older spelling used by youtube_source and scholarly_query.
            enabled = bool(entry.get("enabled", True)) and bool(entry.get("active", True))
            rows.append(
                SourceRow(
                    table=table,
                    source_class=source_class,
                    name=str(entry.get("name") or ""),
                    arena=str(entry.get("arena") or "").strip(),
                    source_family=str(entry.get("source_family") or "").strip(),
                    priority=str(entry.get("priority") or ""),
                    enabled=enabled,
                    language=str(entry.get("language") or "").strip().casefold(),
                    target=target,
                    host=_host_of(target if target.startswith("http") else str(entry.get("homepage") or "")),
                    inactive_reason=str(entry.get("inactive_reason") or "").strip(),
                )
            )
    return rows


def load_arenas(codebook: Path) -> tuple[str, list[str]]:
    """Return the codebook version and the arena names it defines, in declaration order."""
    data = yaml.safe_load(codebook.read_text(encoding="utf-8")) or {}
    version = str(data.get("version") or "")
    arenas = [str(name) for name in (data.get("arenas") or {})]
    return version, arenas


def findings(rows: Sequence[SourceRow], arenas: Sequence[str]) -> list[Finding]:
    """Return the frame's hygiene faults, hard ones first."""
    out: list[Finding] = []

    duplicates = collections.defaultdict(list)
    for row in rows:
        duplicates[row.identity].append(row.name)
    for (table, target), names in sorted(duplicates.items()):
        if len(names) > 1:
            out.append(
                Finding(
                    code="duplicate_row",
                    hard=True,
                    rows=tuple(names),
                    message=(
                        f"`[[{table}]]` declares `{target}` {len(names)}×: "
                        "the same collection path is polled twice and the row count overstates "
                        "distinct sources."
                    ),
                )
            )

    known = set(arenas)
    for row in rows:
        if not row.arena:
            out.append(
                Finding(
                    code="arena_missing",
                    hard=True,
                    rows=(row.name,),
                    message=f"`{row.table}` row `{row.name}` declares no arena.",
                )
            )
        elif known and row.arena not in known:
            out.append(
                Finding(
                    code="arena_unknown",
                    hard=True,
                    rows=(row.name,),
                    message=(
                        f"`{row.table}` row `{row.name}` declares arena `{row.arena}`, "
                        f"which the codebook does not define ({', '.join(sorted(known))})."
                    ),
                )
            )

    for row in rows:
        if row.language and row.language not in DECLARABLE_LANGUAGES:
            out.append(
                Finding(
                    code="language_unknown",
                    hard=True,
                    rows=(row.name,),
                    message=(
                        f"`{row.table}` row `{row.name}` declares language `{row.language}`; "
                        f"expected one of {', '.join(sorted(DECLARABLE_LANGUAGES))}."
                    ),
                )
            )
        if not row.enabled and not row.inactive_reason:
            out.append(
                Finding(
                    code="disabled_without_reason",
                    hard=False,
                    rows=(row.name,),
                    message=(
                        f"`{row.table}` row `{row.name}` is disabled without an "
                        "`inactive_reason`; a retired source should say why it is retired."
                    ),
                )
            )

    by_target = collections.defaultdict(list)
    for row in rows:
        if row.target.startswith("http"):
            by_target[row.target.rstrip("/")].append(f"{row.table}:{row.name}")
    for target, names in sorted(by_target.items()):
        tables = {name.split(":", 1)[0] for name in names}
        if len(names) > 1 and len(tables) == 1:
            continue  # already reported as duplicate_row
        if len(names) > 1:
            out.append(
                Finding(
                    code="target_shared_across_tables",
                    hard=False,
                    rows=tuple(sorted(names)),
                    message=(
                        f"`{target}` is collected through {len(names)} rows in different tables "
                        f"({', '.join(sorted(tables))}); each one produces child records of the "
                        "same page."
                    ),
                )
            )
    return out


def render_markdown(rows: Sequence[SourceRow], arenas: Sequence[str], codebook_version: str,
                    manifest: str) -> str:
    """Render the coverage block, markers included. Deterministic: no timestamps."""
    frame = [row for row in rows if row.arena in set(arenas)] or list(rows)
    lines: list[str] = [
        BLOCK_BEGIN,
        "",
        f"Generated by `python tools/ai26_arena_coverage.py` from `{manifest}` and codebook",
        f"`{codebook_version}`. **Do not edit this block by hand**; `--check` compares it with the",
        "manifest and CI fails when they disagree.",
        "",
        "One row below is one configured sampling path, not a record and not a claim about the",
        f"world. {len(rows)} paths are configured, {sum(1 for r in rows if r.enabled)} enabled.",
        "`fi-host` counts paths served from a Finnish domain (`.fi`) — a property of the URL, not an",
        "inference about content. `declared` counts paths whose row declares `language = fi|sv`.",
        "",
        "| Arena | paths | enabled | fi-host | declared | share fi-host | source classes |",
        "|---|---|---|---|---|---|---|",
    ]
    for arena in arenas:
        group = [row for row in frame if row.arena == arena]
        if not group:
            lines.append(f"| {arena} | 0 | 0 | 0 | 0 | — | — |")
            continue
        enabled = sum(1 for row in group if row.enabled)
        fi_host = sum(1 for row in group if row.fi_host)
        declared = sum(1 for row in group if row.language in {"fi", "sv"})
        classes = collections.Counter(row.source_class for row in group)
        mix = ", ".join(f"{name} {count}" for name, count in classes.most_common())
        share = f"{100 * fi_host / len(group):.0f} %"
        lines.append(
            f"| {arena} | {len(group)} | {enabled} | {fi_host} | {declared} | {share} | {mix} |"
        )
    enabled_total = sum(1 for row in rows if row.enabled)
    fi_total = sum(1 for row in rows if row.fi_host)
    declared_total = sum(1 for row in rows if row.language in {"fi", "sv"})
    share_total = f"{100 * fi_total / len(rows):.0f} %" if rows else "—"
    lines.append(
        f"| **all** | {len(rows)} | {enabled_total} | {fi_total} | {declared_total} | "
        f"{share_total} | — |"
    )

    unattributed = [row for row in rows if row.arena not in set(arenas)]
    if unattributed:
        lines += [
            "",
            f"**{len(unattributed)} path(s) fall outside the codebook's arenas** and are excluded "
            "from the table above; `--check-strict` reports them.",
        ]

    families = collections.Counter(row.source_family for row in frame if row.source_family)
    lines += [
        "",
        f"Distinct `source_family` values in the frame: **{len(families)}**. Families are sampling",
        "rationales, never ideological labels.",
        "",
        BLOCK_END,
    ]
    return "\n".join(lines)


def replace_block(document: str, block: str) -> str:
    """Swap the marked block in ``document``. Raises when the markers are absent."""
    begin = document.find(BLOCK_BEGIN)
    end = document.find(BLOCK_END)
    if begin < 0 or end < 0 or end < begin:
        raise ValueError(f"document has no {BLOCK_BEGIN} … {BLOCK_END} block to replace")
    return document[:begin] + block + document[end + len(BLOCK_END):]


def build(manifest: Path, codebook: Path, doc: Path) -> tuple[str, list[Finding], str]:
    """Return (rendered block, findings, document with the block applied)."""
    rows = load_frame(manifest)
    version, arenas = load_arenas(codebook)
    block = render_markdown(rows, arenas, version, display_path(manifest))
    return block, findings(rows, arenas), replace_block(doc.read_text(encoding="utf-8"), block)


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Report configured AI26 coverage by arena and check it against the document."
    )
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--codebook", type=Path, default=DEFAULT_CODEBOOK)
    parser.add_argument("--doc", type=Path, default=DEFAULT_DOC)
    parser.add_argument("--write", action="store_true", help="rewrite the block in --doc")
    parser.add_argument("--check", action="store_true", help="fail when --doc is out of date")
    parser.add_argument(
        "--check-strict", action="store_true", help="fail on frame findings as well as drift"
    )
    parser.add_argument("--json", action="store_true", help="print the frame as JSON")
    args = parser.parse_args(list(argv) if argv is not None else None)

    block, issues, updated = build(args.manifest, args.codebook, args.doc)
    hard = [issue for issue in issues if issue.hard]

    if args.json:
        import json

        print(json.dumps({"rows": len(load_frame(args.manifest)),
                          "findings": [issue.as_dict() for issue in issues]}, indent=2))
        return 2 if (args.check_strict and hard) else 0

    if args.write:
        args.doc.write_text(updated, encoding="utf-8")
        print(f"rewrote the coverage block in {args.doc} ({len(issues)} finding(s))")
        return 0

    if args.check or args.check_strict:
        stale = args.doc.read_text(encoding="utf-8") != updated
        if stale:
            print(f"{args.doc}: coverage block is out of date; run --write", file=sys.stderr)
        for issue in issues:
            stream = sys.stderr if (issue.hard or args.check_strict) else sys.stdout
            print(f"  [{'hard' if issue.hard else 'info'}] {issue.code}: {issue.message}",
                  file=stream)
        if stale or (args.check_strict and hard):
            return 1
        return 0

    print(block)
    for issue in issues:
        print(f"\n[{'hard' if issue.hard else 'info'}] {issue.code}: {issue.message}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
