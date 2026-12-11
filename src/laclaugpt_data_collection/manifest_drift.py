# -*- coding: utf-8 -*-
"""Detect drift between the deployed source manifest and the tracked plan (issue #206).

The running collection reads a **deployed** manifest under `data/` (gitignored
runtime config). The audited source plan lives in `configs/studies/`. When the
tracked plan gains a source, the running pipeline keeps collecting the old set
until a human redeploys -- and nothing in the cycle reports it.

Measured 2026-10-02: deployed 19 feeds vs tracked 23 (28 jobs), so sources that
were audited, verified and committed produced no records at all. By 2026-10-09
the gap had widened (deployed 19 vs tracked 37 feeds).

This module compares the two files and reports the difference in the same
structural terms the manifest loader uses, so the answer is exact rather than a
diff a human has to read. It is observational: it never writes either file.

The comparison is deliberately **identity-based**, not line-based. A source is
"added" when the tracked plan has an identity the deployed manifest lacks;
"removed" when the deployed manifest has one the tracked plan no longer audits.
Identity is a kind-scoped natural key, because the same URL can legitimately
appear as both a `[[feed]]` and a `[[web_source]]` (they route differently).
"""

from __future__ import annotations

import json
import subprocess
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any

#: Source kinds that can appear in a manifest, in a stable reporting order.
SOURCE_TABLES: tuple[str, ...] = (
    "feed",
    "web_source",
    "bluesky_account",
    "mastodon_account",
    "youtube_source",
    "scholarly_query",
    "x_account",
    "browser_source",
)

#: The identity field for each kind, tried in order. The first present wins.
#: `feed`/`web_source` are keyed on their URL; accounts on their handle/acct;
#: queries on their name, because a query has no URL.
#:
#: `web_source` accepts both spellings its rows use in practice: the AI26 plan
#: and the deployed manifest write `homepage`, while older manifests wrote
#: `url`. Keying on `url` alone made every `web_source` row invisible to this
#: comparison (issue #414), so the gate reported "in sync" over a whole kind.
_IDENTITY_FIELDS: dict[str, tuple[str, ...]] = {
    "feed": ("feed_url",),
    "web_source": ("homepage", "url"),
    "bluesky_account": ("handle", "acct", "actor"),
    "mastodon_account": ("acct", "actor", "handle"),
    "youtube_source": ("channel_url", "channel_id", "url", "name"),
    "scholarly_query": ("name",),
    "x_account": ("handle", "name"),
    "browser_source": ("url", "name"),
}

#: Field aliases that denote the *same* identity for a kind. A `web_source`'s
#: homepage is its URL, so both spellings must produce one label -- otherwise a
#: manifest that switched spelling would read as one source removed and another
#: added, which is exactly the false drift this module exists to avoid.
_IDENTITY_LABELS: dict[str, dict[str, str]] = {
    "web_source": {"homepage": "url", "url": "url"},
}


def _identity(kind: str, row: dict[str, Any]) -> str:
    """Return a stable identity string for one source row, or '' when unknown.

    A trailing slash is ignored so the #205 redirect class does not read as a
    source change.
    """
    labels = _IDENTITY_LABELS.get(kind, {})
    for field in _IDENTITY_FIELDS.get(kind, ("name", "url")):
        value = row.get(field)
        if isinstance(value, str) and value.strip():
            label = labels.get(field, field)
            return row_identity(kind, label, value.strip().rstrip("/"))
    return ""


def row_identity(kind: str, field: str, value: str) -> str:
    """Compose the reported identity, so the CLI and the tests agree on format."""
    return f"{kind}:{field}={value}"


def _enabled(row: dict[str, Any]) -> bool:
    """A row is active unless explicitly disabled (mirrors the loader)."""
    return row.get("enabled", row.get("active", True)) is not False


def load_manifest_rows(path: str | Path) -> dict[str, list[dict[str, Any]]]:
    """Load a manifest into ``{kind: [row, ...]}``, keeping only active rows.

    Uses the same tomllib read and enabled semantics as the runner's loaders so
    drift cannot be reported for a row the pipeline would skip anyway.
    """
    manifest = Path(path)
    if not manifest.is_file():
        raise FileNotFoundError(f"source manifest does not exist: {manifest}")
    data = tomllib.loads(manifest.read_text(encoding="utf-8"))
    out: dict[str, list[dict[str, Any]]] = {}
    for kind in SOURCE_TABLES:
        rows = data.get(kind) or []
        if not isinstance(rows, list):
            raise ValueError(f"source manifest {kind!r} must be an array of tables")
        out[kind] = [row for row in rows if isinstance(row, dict) and _enabled(row)]
    return out


def compare_manifests(deployed: str | Path, tracked: str | Path) -> dict[str, Any]:
    """Compare a deployed manifest against the tracked plan.

    Returns a JSON-serialisable report:

    - ``counts`` -- per kind, the deployed/tracked/added/removed/drift counts.
    - ``added`` -- identities the tracked plan has and the running set lacks
      (the record-level loss #206 describes).
    - ``removed`` -- identities the running set still polls but the tracked plan
      no longer audits (hand-edited or withdrawn).
    - ``in_sync`` -- True when no kind differs in either direction.
    - ``drift_kinds`` -- the kinds that differ, for a one-line summary.
    """
    deployed_rows = load_manifest_rows(deployed)
    tracked_rows = load_manifest_rows(tracked)

    counts: dict[str, dict[str, int]] = {}
    added: list[str] = []
    removed: list[str] = []
    drift_kinds: list[str] = []

    for kind in SOURCE_TABLES:

        def identities(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
            out: dict[str, dict[str, Any]] = {}
            for row in rows:
                key = _identity(kind, row)
                if key:
                    out.setdefault(key, row)
            return out

        have = identities(deployed_rows.get(kind, []))
        want = identities(tracked_rows.get(kind, []))
        kind_added = sorted(set(want) - set(have))
        kind_removed = sorted(set(have) - set(want))
        n_drift = len(kind_added) + len(kind_removed)
        counts[kind] = {
            "deployed": len(have),
            "tracked": len(want),
            "added": len(kind_added),
            "removed": len(kind_removed),
            "drift": n_drift,
        }
        if n_drift:
            drift_kinds.append(kind)
        added.extend(kind_added)
        removed.extend(kind_removed)

    return {
        "deployed_manifest": str(Path(deployed)),
        "tracked_plan": str(Path(tracked)),
        "counts": counts,
        "added": added,
        "removed": removed,
        "in_sync": not drift_kinds,
        "drift_kinds": drift_kinds,
        "deployed_total": sum(c["deployed"] for c in counts.values()),
        "tracked_total": sum(c["tracked"] for c in counts.values()),
    }


def _x_handle(value: str) -> str:
    """Normalize X account identity for plan comparison, not actor classification."""
    handle = value.strip().lstrip("@").casefold()
    if not handle or not all(ch.isascii() and (ch.isalnum() or ch == "_") for ch in handle):
        raise ValueError(f"invalid X account handle: {value!r}")
    return handle


def compare_bridge_targets(
    deployed: str | Path, tracked: str | Path, targets_file: str | Path
) -> dict[str, Any]:
    """Audit an explicitly supplied X bridge target list against both manifests.

    The target file is a private JSON array of X handle strings, not an inferred
    sampling plan. Missing or malformed input is an error, never an all-clear.
    This does not change the plan, assign arenas, or mutate stored records.
    """
    path = Path(targets_file)
    targets = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(targets, list) or any(not isinstance(item, str) for item in targets):
        raise ValueError("bridge target file must be a JSON array of X handle strings")
    bridge = {_x_handle(item) for item in targets}
    if len(bridge) != len(targets):
        raise ValueError("bridge target file contains duplicated X handles")

    def declared(manifest: str | Path) -> set[str]:
        rows = load_manifest_rows(manifest)["x_account"]
        return {
            _x_handle(row["handle"])
            for row in rows
            if isinstance(row.get("handle"), str) and row["handle"].strip()
        }

    deployed_handles = declared(deployed)
    tracked_handles = declared(tracked)
    undeclared = sorted(bridge - tracked_handles)
    undeployed = sorted(bridge - deployed_handles)
    return {
        "checked": True,
        "bridge_target_count": len(bridge),
        "tracked_x_count": len(tracked_handles),
        "deployed_x_count": len(deployed_handles),
        "undeclared_bridge_handles": undeclared,
        "undeployed_bridge_handles": undeployed,
        "in_sync": not undeclared and not undeployed,
        "sampling_decision_required": bool(undeclared),
    }


def drift_summary(report: dict[str, Any]) -> str:
    """One-line human summary, suitable for a log line or a cron notification."""
    if report["in_sync"]:
        return "source manifest in sync with the tracked plan"
    bridge = report.get("x_bridge")
    if bridge and not bridge["in_sync"]:
        names = ", ".join(bridge["undeclared_bridge_handles"])
        return f"source manifest DRIFT: undeclared X bridge targets: {names or 'none'}; undeployed: {len(bridge['undeployed_bridge_handles'])}"
    parts = [
        f"{kind}: {report['counts'][kind]['deployed']}->{report['counts'][kind]['tracked']}"
        for kind in report["drift_kinds"]
    ]
    return (
        f"source manifest DRIFT: deployed {report['deployed_total']} vs tracked "
        f"{report['tracked_total']} ({', '.join(parts)}); "
        f"{len(report['added'])} audited source(s) not deployed, "
        f"{len(report['removed'])} deployed source(s) no longer audited"
    )


def baseline_provenance(
    tracked: str | Path,
    *,
    run: "Callable[[list[str]], tuple[int, str]] | None" = None,
) -> dict[str, Any]:
    """Where the tracked baseline came from, and whether it can be believed as current (#699).

    The drift comparison is only as good as its baseline. Measured on 2026-12-10, the running checker
    compared the deployed manifest against a working-tree copy in a checkout 196 commits behind
    `origin/main`, so the "removed" feeds were audited long ago and the "added" source had been merged
    since — the report described the checkout, not the plan. Worse, current `main` does not track
    `data/config/ai26.sources.toml` at all, so a baseline can exist only in somebody's working tree.

    This function does not fix that by guessing a better path; it records which baseline was used and
    whether it is current, so a drift report that is an artefact of a stale checkout says so.
    """
    path = Path(tracked).resolve()

    def git(args: list[str]) -> tuple[int, str]:
        if run is not None:
            return run(["git", "-C", str(path.parent), *args])
        completed = subprocess.run(
            ["git", "-C", str(path.parent), *args], capture_output=True, text=True, check=False
        )
        return completed.returncode, completed.stdout.strip()

    code, root = git(["rev-parse", "--show-toplevel"])
    if code != 0:
        return {
            "tracked_path": str(path),
            "status": "outside_git",
            "repository": None,
            "behind_origin_main": None,
            "tracked_on_origin_main": None,
        }
    repository = Path(root).name
    code, head = git(["rev-parse", "--short", "HEAD"])
    behind: int | None = None
    code_b, count = git(["rev-list", "--count", "HEAD..origin/main"])
    if code_b == 0 and count.isdigit():
        behind = int(count)
    relative = path.relative_to(root).as_posix()
    code_m, _ = git(["cat-file", "-e", f"origin/main:{relative}"])
    tracked_on_main = code_m == 0
    if behind is None:
        status = "origin_main_unavailable"
    elif behind > 0:
        status = "stale_checkout"
    elif not tracked_on_main:
        status = "untracked_on_origin_main"
    else:
        status = "current"
    return {
        "tracked_path": str(path),
        "status": status,
        "repository": repository,
        "head": head if code == 0 else None,
        "behind_origin_main": behind,
        "tracked_on_origin_main": tracked_on_main,
    }


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        prog="laclaugpt-collect manifest-drift",
        description="Report how the deployed source manifest differs from the tracked plan.",
    )
    parser.add_argument("--deployed", required=True, help="the manifest the pipeline reads")
    parser.add_argument("--tracked", required=True, help="the audited plan in configs/studies/")
    parser.add_argument(
        "--fail-on-drift",
        action="store_true",
        help="exit 1 when the manifests differ (for a CI/cron gate)",
    )
    parser.add_argument(
        "--bridge-targets", help="private JSON array of X handles used by an external bridge"
    )
    args = parser.parse_args(argv)

    report = compare_manifests(args.deployed, args.tracked)
    report["baseline"] = baseline_provenance(args.tracked)
    if args.bridge_targets:
        report["x_bridge"] = compare_bridge_targets(
            args.deployed, args.tracked, args.bridge_targets
        )
        report["in_sync"] = report["in_sync"] and report["x_bridge"]["in_sync"]
    print(json.dumps(report, indent=2, sort_keys=True))
    print(drift_summary(report), file=__import__("sys").stderr)
    if args.fail_on_drift and not report["in_sync"]:
        return 1
    return 0
