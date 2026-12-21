#!/usr/bin/env python3
"""Read-only AI26 runtime staleness check: repository versus what actually runs.

Issue #277: a merged fix stays inert until someone deploys it by hand. Three runtime
copies exist -- the two private config files and the code checkout the cron entrypoints
import -- and until now only the source manifest had a drift field, which was reported
every cycle and false for days without anyone acting on it. This reports *all* of them,
in one line each, and exits non-zero when any is stale, so a human or a scheduler can
gate on it.

Read-only by construction: it hashes files, reads local Git refs and, with ``--import-path``,
asks an interpreter where a package resolves from. It never copies, writes, applies,
fetches by default or touches the database. Nothing here authorizes a deployment; the
reviewed procedure stays in ``docs/AI26_LASKIN_RUNTIME_RELEASE_GATE.md``.

    python scripts/check_ai26_runtime.py                     # this checkout
    python scripts/check_ai26_runtime.py --fetch             # refresh refs first
    python scripts/check_ai26_runtime.py --checkout ../LaclauGPT-Data-Analysis
    python scripts/check_ai26_runtime.py --json

Exit codes: 0 everything in sync, 1 something is stale, 2 the check could not be made.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

#: Tracked-versus-deployed pairs, mirroring the defaults of the deploy tools that own
#: them: ``deploy_ai26_sources.py`` and ``deploy_ai26_study_config.py``. Those two stay
#: the source of truth for the paths; keep this table in step with them.
RUNTIME_CONFIG_PAIRS: tuple[tuple[str, Path, Path], ...] = (
    (
        "ai26.sources.toml",
        Path("configs/studies/ai26.sources.example.toml"),
        Path("data/config/ai26.sources.toml"),
    ),
    (
        "ai26.yaml",
        Path("configs/studies/ai26.example.yaml"),
        Path("data/config/ai26.yaml"),
    ),
)

#: A package whose import location proves which checkout the interpreter actually runs.
IMPORT_PROBE = "laclaugpt_data_collection"


@dataclass(frozen=True)
class Finding:
    """One runtime copy, and whether it matches the repository."""

    name: str
    ok: bool
    detail: str

    def line(self) -> str:
        return f"runtime {self.name:<24} {'ok' if self.ok else 'STALE':<6} {self.detail}"


def digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _load_structured(path: Path) -> object | None:
    """Parse TOML or YAML, or return None when the format is not one of those."""
    suffix = path.suffix.lower()
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    if suffix == ".toml":
        import tomllib
        try:
            return tomllib.loads(text)
        except tomllib.TOMLDecodeError:
            return None
    if suffix in (".yaml", ".yml"):
        try:
            import yaml  # type: ignore[import-untyped]
        except ModuleNotFoundError:
            return None
        try:
            return yaml.safe_load(text)
        except yaml.YAMLError:
            return None
    return None


def _identities(document: object) -> dict[str, dict[str, object]] | None:
    """Map ``kind:name`` to the entry, for every list of named records in a config document.

    A source also answers to its recorded former names. The manifest that FI27 was merged into
    renames rows as it absorbs them (``hs_ai`` -> ``fi27_hs_tuoreimmat``) and keeps the old
    identity in ``legacy_source_id``; comparing by current name alone reported every rename as
    one source removed plus one added, so the drift flag was permanently true and carried no
    information (#363). Aliases are *additional* keys, never replacements: a name that exists
    in neither file still reads as a change.
    """
    if not isinstance(document, dict):
        return None
    found: dict[str, dict[str, object]] = {}
    for key, value in document.items():
        if not isinstance(value, list):
            continue
        for entry in value:
            if not (isinstance(entry, dict) and isinstance(entry.get("name"), str)):
                continue
            found[f"{key}:{entry['name']}"] = entry
            aliases = [entry.get("legacy_source_id")]
            extra = entry.get("aliases")
            if isinstance(extra, str):
                aliases.append(extra)
            elif isinstance(extra, list):
                aliases.extend(extra)
            for alias in aliases:
                if isinstance(alias, str) and alias and alias != entry["name"]:
                    found.setdefault(f"{key}:{alias}", entry)
    return found or None


def _alias_keys(kind: str, entry: dict[str, object]) -> set[str]:
    """Every identity a row answers to: its current name plus recorded former names."""
    keys = {f"{kind}:{entry['name']}"}
    aliases = [entry.get("legacy_source_id")]
    extra = entry.get("aliases")
    if isinstance(extra, str):
        aliases.append(extra)
    elif isinstance(extra, list):
        aliases.extend(extra)
    for alias in aliases:
        if isinstance(alias, str) and alias:
            keys.add(f"{kind}:{alias}")
    return keys


def _is_explicitly_inactive(entry: dict[str, object]) -> bool:
    """A row the manifest declares but does not collect.

    ``active = false`` and ``enabled = false`` are how this project records a documented
    intention that is deliberately not polled (a superseded feed, a source whose URL is
    awaiting verification). Such a row missing from the deployed copy is not lost coverage,
    and treating it as a removal kept the drift flag on for a decision that had already been
    made in the repository (#363).
    """
    return entry.get("active") is False or entry.get("enabled") is False


def semantic_drift(tracked: Path, deployed: Path) -> tuple[list[str], list[str], list[str]] | None:
    """Identity-level comparison: which sources were added, removed, or changed in place.

    Returns ``None`` when either file cannot be parsed -- in that case the byte comparison stands,
    because a comparison that silently degrades to "no drift" is worse than no comparison.
    """
    left = _identities(_load_structured(tracked))
    right = _identities(_load_structured(deployed))
    if left is None or right is None:
        return None
    added = sorted(set(right) - set(left))
    # A row is present in production when *any* of its identities is: a rename that records its
    # former name must not read as one removal plus one addition (#363). A row the tracked
    # manifest declares explicitly inactive is documented intent, not a coverage loss; an active
    # row that vanished is still reported.
    removed = sorted(
        key
        for key in set(left) - set(right)
        if not _is_explicitly_inactive(left[key])
        and not (_alias_keys(key.rsplit(":", 1)[0], left[key]) & set(right))
    )
    changed = sorted(
        key for key in set(left) & set(right)
        if left[key] != right[key]
    )
    return added, removed, changed


def compare_config(name: str, tracked: Path, deployed: Path) -> Finding:
    """Compare one tracked config file with the private runtime copy of it.

    Byte equality is reported when it holds. When it does not, the comparison falls back to the
    *identities* -- which sources exist -- because a private deployment is allowed to differ in
    fields such as ``active`` without that being drift. The raw-byte hash is stricter than the deploy
    tool it guards (the deploy tool's own drift field reports ``in_sync`` at 84/84 planned sources),
    so a single deliberate private toggle made this line read STALE forever and stopped carrying
    signal (#359).

    A source that was added or removed is still STALE: that is a coverage change, and it must be seen.
    """
    if not tracked.is_file():
        return Finding(name, False, f"tracked file is missing: {tracked}")
    tracked_digest = digest(tracked.read_bytes())
    if not deployed.is_file():
        return Finding(name, False, f"not deployed: {deployed} (tracked {tracked_digest[:12]})")
    deployed_digest = digest(deployed.read_bytes())
    if tracked_digest == deployed_digest:
        return Finding(name, True, f"sha256 {tracked_digest[:12]}")

    drift = semantic_drift(tracked, deployed)
    if drift is not None:
        added, removed, changed = drift
        if not added and not removed:
            detail = f"same identities, {len(changed)} field difference(s) (private override)"
            if changed:
                detail += f": {', '.join(changed[:3])}{'...' if len(changed) > 3 else ''}"
            return Finding(name, True, detail)
        parts = []
        if added:
            parts.append(f"added {len(added)}: {', '.join(added[:3])}")
        if removed:
            parts.append(f"removed {len(removed)}: {', '.join(removed[:3])}")
        return Finding(name, False, "drift: " + "; ".join(parts))

    return Finding(
        name,
        False,
        f"drift: tracked {tracked_digest[:12]} != deployed {deployed_digest[:12]} ({deployed})",
    )


def git(*args: str, cwd: Path) -> str:
    result = subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, check=False
    )
    return result.stdout.strip() if result.returncode == 0 else ""


def compare_checkout(name: str, checkout: Path, *, fetch: bool) -> Finding:
    """Compare a working checkout with its own ``origin/main``.

    Uses the local remote-tracking ref, so the check needs no network. ``fetch`` is the
    caller's explicit opt-in for a truthful comparison against the real remote.
    """
    if not (checkout / ".git").exists():
        return Finding(name, False, f"not a Git checkout: {checkout}")
    dirty_paths: list[str] = []
    if fetch:
        try:
            for args in (["fetch", "--quiet", "origin", "+refs/heads/main:refs/remotes/origin/main"],
                         ["symbolic-ref", "--short", "HEAD"], ["status", "--porcelain"]):
                result = subprocess.run(["git", *args], cwd=checkout, capture_output=True,
                                        text=True, check=True, timeout=30)
                if args[0] == "symbolic-ref" and result.stdout.strip() != "main":
                    # #552: name the branch. "must be on main" alone left an operator guessing
                    # whether the checkout was detached or parked on someone's feature branch.
                    found = result.stdout.strip() or "(detached HEAD)"
                    return Finding(name, False, f"production checkout must be on main (found {found})")
                if args[0] == "status":
                    # #552: a dirty tree used to return here, which hid a 20-commit deployment lag
                    # behind one "local changes" line. Report both conditions in one finding, so an
                    # operator fixing the tree does not discover the lag only on the next cycle.
                    # Untracked paths are tolerated here for the same reason as below (#277).
                    dirty_paths = [line.strip() for line in result.stdout.splitlines() if line.strip()]
        except (OSError, subprocess.SubprocessError):
            return Finding(name, False, "cannot verify clean checkout against freshly fetched origin/main")
    head = git("rev-parse", "--short", "HEAD", cwd=checkout)
    upstream = git("rev-parse", "--short", "refs/remotes/origin/main", cwd=checkout)
    if not head or not upstream:
        return Finding(name, False, f"cannot resolve HEAD and origin/main in {checkout}")
    counts = git("rev-list", "--left-right", "--count", "HEAD...refs/remotes/origin/main", cwd=checkout)
    if len(counts.split()) != 2 or not all(n.isdigit() for n in counts.split()):
        return Finding(name, False, "cannot verify revision counts")
    ahead, behind = counts.split()
    if not dirty_paths:
        dirty_paths = [line.strip() for line in git("status", "--porcelain", cwd=checkout).splitlines()
                       if line.strip()]
    # #277: untracked paths (a checkout's own .venv, logs, caches) are visible but not blocking;
    # #552: a *tracked* modification is blocking when the caller asked for a truthful comparison
    # against a fetched origin, because then the code that would run is not the reviewed code.
    tracked_changes = [entry for entry in dirty_paths if not entry.startswith("??")]
    untracked = len(dirty_paths) - len(tracked_changes)
    suffix = ""
    if dirty_paths:
        preview = ", ".join(dirty_paths[:3])
        more = f" (+{len(dirty_paths) - 3} more)" if len(dirty_paths) > 3 else ""
        suffix = f", {len(dirty_paths)} uncommitted path(s): {preview}{more}"
        if untracked and not tracked_changes:
            suffix += " (untracked only)"
    if ahead.strip() not in ("", "0"):
        return Finding(
            name,
            False,
            f"{ahead.strip()} commit(s) ahead of origin/main (HEAD {head}, origin/main {upstream})"
            f" - not the reviewed revision{suffix}",
        )
    if behind.strip() not in ("", "0") and tracked_changes:
        return Finding(
            name,
            False,
            f"{behind.strip()} commit(s) behind origin/main (HEAD {head}, origin/main {upstream})"
            f" and dirty{suffix}",
        )
    if tracked_changes and fetch:
        return Finding(name, False, f"production checkout contains local changes{suffix}")
    if behind.strip() in ("", "0"):
        return Finding(name, True, f"{head} == origin/main {upstream}{suffix}")
    return Finding(
        name,
        False,
        f"{behind.strip()} commit(s) behind origin/main (HEAD {head}, origin/main {upstream}){suffix}",
    )


def compare_import_path(name: str, checkout: Path) -> Finding:
    """Ask the checkout's interpreter which copy of the package it imports."""
    if not (checkout / "src" / IMPORT_PROBE).is_dir():
        # A sibling repository has no such package: probing it would report drift that
        # cannot exist. The probe is only meaningful for the checkout that owns it.
        return Finding(name, True, f"{IMPORT_PROBE} is not part of this checkout; skipped")
    python = checkout / ".venv" / "bin" / "python"
    if not python.is_file():
        return Finding(name, True, f"no {python}; skipped")
    probe = (
        "import importlib.util, json;"
        f"spec = importlib.util.find_spec({IMPORT_PROBE!r});"
        "print(json.dumps(spec.origin if spec else None))"
    )
    result = subprocess.run([str(python), "-c", probe], capture_output=True, text=True, check=False)
    if result.returncode != 0:
        return Finding(name, False, f"probe failed under {python}: {result.stderr.strip()[:120]}")
    origin = json.loads(result.stdout.strip() or "null")
    if not origin:
        return Finding(name, False, f"{IMPORT_PROBE} not importable under {python}")
    inside = Path(origin).resolve().is_relative_to(checkout.resolve())
    return Finding(
        name,
        inside,
        f"{origin}" if inside else f"outside this checkout: {origin}",
    )


#: Declared runtime dependencies whose absence degrades the pipeline *silently*.
#: ``langdetect`` is the case that produced issue #294: it is declared in pyproject's
#: ``[feeds]`` extra, and without it ``resolve_language`` returns ``detector_unavailable`` --
#: a blank label that looks exactly like "this text could not be classified". The
#: parliamentary arena collected 296 rows with no language while the study declared
#: ``languages: [en, fi]``, and nothing in any log said why.
DECLARED_IMPORTS: tuple[str, ...] = ("feedparser", "langdetect", "pymongo", "redis")


def compare_dependencies(
    checkout: Path, *, imports: tuple[str, ...] = DECLARED_IMPORTS
) -> Finding:
    """Check that declared dependencies import under the checkout's own interpreter."""
    python = checkout / ".venv" / "bin" / "python"
    if not python.exists():
        return Finding("dependencies", True, f"no {python}; skipped")
    missing: list[str] = []
    for module in imports:
        result = subprocess.run(
            [str(python), "-c", f"import {module}"],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            missing.append(module)
    if missing:
        return Finding(
            "dependencies",
            False,
            "declared but not importable: " + ", ".join(missing)
            + " (installs from pyproject; a missing detector blanks labels silently)",
        )
    return Finding("dependencies", True, f"{len(imports)} declared import(s) present")

#: Files whose upstream change can alter what a stored record means or how it validates.
#: A checkout that is behind on any of these must not write records (#457). Everything else
#: is coverage or behaviour drift: visible, but not a reason to stop collecting.
SCHEMA_AFFECTING_PREFIXES = (
    "src/laclaugpt_data_collection/canonical",
    "src/laclaugpt_data_collection/models",
    "src/laclaugpt_data_collection/analysis_schema_compat",
    "schemas/",
)

# Cover newly introduced package files that name their schema responsibilities
# without living under one of the established prefixes (#468).
SCHEMA_FILENAME_HINTS = ("canonical", "model", "schema")


def is_schema_affecting_path(path: str) -> bool:
    if path.startswith(SCHEMA_AFFECTING_PREFIXES):
        return True
    if not path.startswith("src/laclaugpt_data_collection/"):
        return False
    return any(hint in Path(path).name.lower() for hint in SCHEMA_FILENAME_HINTS)


def code_drift_blockers(findings: list[Finding], checkouts: list[Path]) -> tuple[list[str], list[str]]:
    """Decide whether code drift blocks a write: ``(schema_paths, blocking_reasons)``.

    Split out of :func:`main` so the decision can be tested against synthetic repositories
    instead of by editing the live checkout (#457).
    """
    schema_paths: list[str] = []
    blocking_reasons: list[str] = []
    for checkout in checkouts:
        label = f"code ({checkout.name})"
        finding = next((f for f in findings if f.name == label), None)
        if finding is None or finding.ok:
            continue
        if "commit(s) behind origin/main" not in finding.detail or "ahead" in finding.detail or "uncommitted" in finding.detail:
            blocking_reasons.append(f"{label}: unverified checkout state")
            continue
        changed = git("diff", "--name-only", "HEAD..refs/remotes/origin/main", cwd=checkout)
        if not changed:
            blocking_reasons.append(f"{label}: cannot inspect changed files")
            continue
        affected = [
            name for name in changed.splitlines()
            if is_schema_affecting_path(name)
        ]
        if affected:
            schema_paths.extend(f"{checkout.name}/{name}" for name in affected)
            blocking_reasons.append(f"{label}: schema-affecting changes upstream")
    return schema_paths, blocking_reasons


def collect(root: Path, checkouts: list[Path], *, fetch: bool) -> list[Finding]:
    findings = [
        compare_config(name, root / tracked, root / deployed)
        for name, tracked, deployed in RUNTIME_CONFIG_PAIRS
    ]
    # Dependencies belong to the repository that declares them, not to every sibling
    # checkout: probing these imports inside a sibling would report that repository's
    # environment as a defect of this one.
    findings.append(compare_dependencies(root))
    for checkout in checkouts:
        label = f"code ({checkout.name})"
        findings.append(compare_checkout(label, checkout, fetch=fetch))
        findings.append(compare_import_path(f"import ({checkout.name})", checkout))
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent,
                        help="Repository root owning the tracked and deployed configs")
    parser.add_argument("--checkout", type=Path, action="append", default=None,
                        help="Checkout to compare with origin/main; repeatable (default: --root)")
    parser.add_argument("--fetch", action="store_true",
                        help="Run `git fetch origin main` first; needs network and a clean tree")
    parser.add_argument("--json", action="store_true", help="Machine-readable output")
    args = parser.parse_args(argv)

    root = args.root.resolve()
    checkouts = [path.resolve() for path in (args.checkout or [root])]
    findings = collect(root, checkouts, fetch=args.fetch)
    stale = [finding for finding in findings if not finding.ok]

    # #457: distinguish an out-of-date but schema-compatible checkout from
    # a checkout whose record-writing contract could have changed.
    schema_paths, blocking_reasons = code_drift_blockers(findings, checkouts)
    for finding in stale:
        if finding.name.startswith("code ("):
            continue
        if finding.name != "ai26.sources.toml":
            blocking_reasons.append(f"{finding.name}: {finding.detail}")
    # Missing audited sources are a sampling alert, not a reason to stop healthy feeds.
    coverage_alerts = [f.detail for f in stale if f.name == "ai26.sources.toml"]
    for _ in coverage_alerts:
        print("AI26 SOURCE COVERAGE ALERT: audited source manifest differs from deployment; review source additions/removals", file=sys.stderr)
    verdict = {
        "coverage_alerts": coverage_alerts,
        "stale": bool(stale),
        "blocking": bool(blocking_reasons),
        "blocking_reasons": blocking_reasons,
        "schema_changed_paths": sorted(set(schema_paths)),
        "status": "blocked" if blocking_reasons else ("stale_compatible" if stale else "in_sync"),
        "findings": [dict(name=f.name, ok=f.ok, detail=f.detail) for f in findings],
    }
    # #602: source-manifest drift is deliberately non-blocking for collection, but it
    # must never be invisible. A declared-but-undeployed stratum is a sampling fact,
    # not a runtime fault, so it is reported as an escalation the wrapper and health
    # reader surface while collection continues.
    source_drift = next((f for f in findings if f.name == "ai26.sources.toml" and not f.ok), None)
    escalations = [f"source manifest drift: {source_drift.detail}"] if source_drift else []
    verdict["source_manifest_drift"] = source_drift is not None
    verdict["escalations"] = escalations
    if args.json:
        print(json.dumps(verdict, indent=2))
    else:
        for finding in findings:
            print(finding.line())
        for escalation in escalations:
            print(f"runtime ESCALATION: {escalation}")
        print(f"runtime result: {verdict['status']} ({len(stale)} of {len(findings)} checks)")
    return 2 if blocking_reasons else (1 if stale else 0)


if __name__ == "__main__":
    sys.exit(main())
