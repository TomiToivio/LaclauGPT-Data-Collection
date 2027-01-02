"""Per-host, per-source verification matrix for AI26 (#494).

The issue asks for a host-by-host audit: every declared source, which host collects it, whether it is enabled,
when it last produced a record, whether those records reached the shared database, and which records cannot be
attributed to a declared source at all. Doing that by hand produces a table nobody can re-run; doing it here
produces a table a second agent can reproduce, and makes the difference between "no new content" and "broken
ingestion" a reported fact instead of an assumption.

Design rules, because this is an audit:

- **Read-only.** Records are supplied by the caller; nothing is written and no store is modified.
- **Declared versus observed.** A source that is declared but has no records is `never`, not "empty content";
  a record whose source is not declared is counted under `unattributed`, not silently attributed.
- **Local-only is a distinct verdict.** A host whose capture service reports `distributed.enabled = false` is
  collecting into a local store, which is a defect for this issue rather than a quiet success.
- **Freshness is explicit.** `stale` uses the caller's window and says so; nothing is called "broken" on a
  threshold this tool invented.
"""

from __future__ import annotations

import argparse
import json
import sys
import tomllib
import urllib.error
import urllib.request
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

__all__ = [
    "classify",
    "declared_sources",
    "evidence",
    "parse_probe",
    "render_markdown",
]

#: Manifest tables that declare a collectable source, and the key that names it.
_SOURCE_TABLES: dict[str, tuple[str, str]] = {
    "feed": ("name", "rss"),
    "x_account": ("handle", "x"),
    "bluesky_account": ("handle", "bluesky"),
    "mastodon_account": ("acct", "mastodon"),
    "web_source": ("name", "web"),
    "youtube_source": ("name", "youtube"),
    "reddit_source": ("name", "reddit"),
}


def declared_sources(manifest_path: str | Path) -> list[dict[str, Any]]:
    """Every source the manifest declares, with the platform table it came from.

    A row is `enabled` unless it says otherwise: the manifest's inactive rows carry `enabled = false` plus a
    reason, and treating a missing key as "off" would report a live source as dormant.
    """
    payload = tomllib.loads(Path(manifest_path).read_text(encoding="utf-8"))
    sources: list[dict[str, Any]] = []
    for table, (key, platform) in _SOURCE_TABLES.items():
        for row in payload.get(table, []) or []:
            name = str(row.get(key) or "").strip()
            if not name:
                continue
            sources.append(
                {
                    "source": name,
                    "platform": platform,
                    "table": table,
                    "arena": str(row.get("arena") or ""),
                    "enabled": row.get("enabled", True) is not False
                    and row.get("active", True) is not False,
                    "schedule": str(row.get("schedule") or row.get("cron") or ""),
                    "declared_reason": str(row.get("inactive_reason") or ""),
                }
            )
    return sorted(sources, key=lambda item: (item["platform"], item["source"].casefold()))


def _record_source(record: Mapping[str, Any], declared: Mapping[str, Any] | None = None) -> str:
    """The declared source this record belongs to, by name or — for social records — by the author handle.

    X records carry no `source_name`: the handle is the only link back to a declared `[[x_account]]` row, and
    Bluesky records carry the account in `source.author`. Without that fallback a matrix reports every social
    source as "never" while thousands of its records sit in the store, which is the kind of false negative
    this audit exists to prevent.
    """
    source = record.get("source") or {}
    raw = source.get("raw_metadata") or {}
    for candidate in (
        raw.get("source_name"),
        (record.get("provenance") or [{}])[0].get("metadata", {}).get("source_name"),
    ):
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()
    if declared:
        # Issue #503: a capture from a declared account's page can hold posts written by other
        # accounts (retweets, quote chains). The observed page handle is then the honest link back
        # to the declared source; without it the source reads "never" while its page was captured.
        metadata = (record.get("provenance") or [{}])[0].get("metadata", {})
        candidates = (
            source.get("author") or raw.get("handle"),
            metadata.get("observed_handle"),
        )
        for candidate in candidates:
            author = str(candidate or "").strip().casefold()
            if author and author in declared:
                return declared[author]["source"]
    return ""


def _insertion_time(record: Mapping[str, Any]) -> datetime | None:
    """When the document entered the corpus, from a Mongo ObjectId when the record has no timestamp.

    A record can carry no `collected_at` (RSS and social records often do not), and a table that shows "—" for
    a source that wrote an hour ago would read as broken ingestion. The ObjectId's generation time is the
    insertion time, which is the fact this audit is about.
    """
    identifier = record.get("_id")
    generation = getattr(identifier, "generation_time", None)
    return generation if isinstance(generation, datetime) else None


def _record_time(record: Mapping[str, Any]) -> datetime | None:
    for container, key in (
        (record.get("source") or {}, "collected_at"),
        (record.get("source") or {}, "created_at"),
    ):
        value = container.get(key)
        if isinstance(value, str) and value.strip():
            try:
                stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                continue
            return stamp if stamp.tzinfo else stamp.replace(tzinfo=UTC)
    return _insertion_time(record)


def _record_machine(record: Mapping[str, Any]) -> str:
    provenance = record.get("provenance") or []
    for event in provenance:
        machine = (event.get("metadata") or {}).get("machine")
        if isinstance(machine, str) and machine.strip():
            return machine.strip()
    return ""


def evidence(
    records: Iterable[Mapping[str, Any]],
    declared: list[dict[str, Any]],
    *,
    window_hours: int = 24,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Observed counts per declared source, plus what could not be attributed."""
    moment = now or datetime.now(UTC)
    since = moment - timedelta(hours=max(int(window_hours), 1))
    by_declared = {item["source"].casefold(): item for item in declared}
    stats: dict[str, dict[str, Any]] = {
        item["source"].casefold(): {
            "source": item["source"],
            "platform": item["platform"],
            "total": 0,
            "in_window": 0,
            "last_seen": None,
            "machines": set(),
            "future_dated": 0,
        }
        for item in declared
    }
    unattributed: dict[str, Any] = {
        "total": 0,
        "in_window": 0,
        "last_seen": None,
        "machines": set(),
        "future_dated": 0,
    }
    horizon = moment + timedelta(hours=1)
    handles = {
        item["source"].casefold(): item
        for item in declared
        if item["platform"] in {"x", "bluesky", "mastodon"}
    }
    for record in records:
        name = _record_source(record, handles)
        bucket = stats.get(name.casefold()) or unattributed
        bucket["total"] += 1
        stamp = _record_time(record)
        if stamp is not None:
            last = bucket["last_seen"]
            bucket["last_seen"] = stamp if last is None else max(stamp, last)
            if stamp > horizon:
                # A future timestamp is a data-integrity fact, not evidence of freshness: report it and do
                # not let it count as a record collected inside the window.
                bucket["future_dated"] = bucket.get("future_dated", 0) + 1
                continue
            if stamp >= since:
                bucket["in_window"] += 1
        machine = _record_machine(record)
        if machine:
            bucket["machines"].add(machine)
    for bucket in [*stats.values(), unattributed]:
        bucket["machines"] = sorted(bucket["machines"])
    return {
        "window_hours": max(int(window_hours), 1),
        "as_of_utc": moment.isoformat(timespec="seconds"),
        "sources": stats,
        "unattributed": unattributed,
        "declared": by_declared,
    }


def parse_probe(status: Mapping[str, Any] | None, *, host: str = "") -> dict[str, Any]:
    """What one capture service's `/status` says about where *that host's* records go.

    A probe describes a host's current configuration, not a source's history: records that are in the shared
    database reached it, whatever the service says now. So the probe is reported per host and never used to
    relabel a source's counts.
    """
    if not status:
        return {
            "host": host,
            "reachable": False,
            "distributed": None,
            "reason": "no probe",
            "verdict": "unreachable",
        }
    distributed = status.get("distributed") or {}
    enabled = bool(distributed.get("enabled"))
    return {
        "host": host,
        "reachable": True,
        "verdict": "central" if enabled else "local-only",
        "active": bool(status.get("active")),
        "study": str(status.get("study") or ""),
        "captures": int(status.get("stats", {}).get("captures", 0) or 0),
        "distributed": enabled,
        "reason": str(distributed.get("reason") or ""),
    }


def probe_status(url: str, *, timeout: float = 4.0) -> dict[str, Any] | None:
    """Read a capture service's `/status`; ``None`` when it is not reachable."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:  # noqa: S310 - explicit operator URL
            return json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return None


def classify(
    entry: Mapping[str, Any], observed: Mapping[str, Any], probe: Mapping[str, Any] | None = None
) -> str:
    """One verdict per declared source, in a vocabulary an operator can act on."""
    if not entry.get("enabled"):
        return "disabled"
    if observed.get("total", 0) == 0:
        return "never"
    if observed.get("in_window", 0) == 0:
        return "stale"
    return "ok"


def render_markdown(matrix: Mapping[str, Any], probe: Mapping[str, Any] | None = None) -> str:
    """The table the issue asks for, with UTC timestamps and no record content."""
    lines = [
        "| source | platform | enabled | records | in window | last seen (UTC) | machines | status |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for entry in matrix["declared"].values():
        observed = matrix["sources"].get(entry["source"].casefold(), {})
        status = classify(entry, observed, probe)
        last = observed.get("last_seen")
        lines.append(
            f"| {entry['source']} | {entry['platform']} | {'yes' if entry['enabled'] else 'no'} | "
            f"{observed.get('total', 0)} | {observed.get('in_window', 0)} | "
            f"{last.isoformat(timespec='seconds') if last else '—'} | "
            f"{', '.join(observed.get('machines') or []) or '—'} | {status} |"
        )
    unattributed = matrix["unattributed"]
    lines.append(
        f"| _(unattributed)_ | — | — | {unattributed['total']} | {unattributed['in_window']} | "
        f"{unattributed['last_seen'].isoformat(timespec='seconds') if unattributed['last_seen'] else '—'} | "
        f"{', '.join(unattributed['machines']) or '—'} | unattributed |"
    )
    probes = [probe] if isinstance(probe, Mapping) else list(probe or [])
    if probes:
        lines.append("")
        lines.append("| host | reachable | active | distributed | captures | verdict | reason |")
        lines.append("| --- | --- | --- | --- | --- | --- | --- |")
        for item in probes:
            lines.append(
                f"| {item.get('host') or 'this host'} | {item.get('reachable')} | {item.get('active')} | "
                f"{item.get('distributed')} | {item.get('captures', 0)} | {item.get('verdict')} | "
                f"{item.get('reason') or '—'} |"
            )
        local_only = [item for item in probes if item.get("verdict") == "local-only"]
        if local_only:
            lines.append("")
            lines.append(
                "**A probed host is collecting into a local store** (`distributed.enabled = false`): its records "
                "do not reach the shared database and must not be counted as central ingestion."
            )
    future = [name for name, observed in matrix["sources"].items() if observed.get("future_dated")]
    if matrix["unattributed"].get("future_dated"):
        future.append("_unattributed_")
    if future:
        lines.append("")
        lines.append(
            f"**Future-dated collection timestamps** on: {', '.join(sorted(future))} — counted, not treated as fresh."
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, help="AI26 sources manifest (TOML)")
    parser.add_argument("--mongodb-uri", required=True)
    parser.add_argument("--mongodb-database", required=True)
    parser.add_argument("--mongodb-collection", default="ai26__records")
    parser.add_argument("--project", default="ai26")
    parser.add_argument("--window-hours", type=int, default=24)
    parser.add_argument(
        "--probe", default="", help="capture service /status URL, e.g. http://127.0.0.1:8765/status"
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    try:
        from pymongo import MongoClient
    except ImportError:  # pragma: no cover - optional dependency
        print("pymongo is not installed; install the [distributed] extra", file=sys.stderr)
        return 2

    declared = declared_sources(args.manifest)
    client = MongoClient(args.mongodb_uri, serverSelectionTimeoutMS=5000)
    projection = {"source": 1, "provenance": 1, "_id": 0}
    records = client[args.mongodb_database][args.mongodb_collection].find(
        {"project_id": args.project}, projection
    )
    matrix = evidence(records, declared, window_hours=args.window_hours)
    probes = []
    for spec in [item for item in (args.probe or "").split(",") if item.strip()]:
        label, _, url = spec.partition("=") if "=" in spec else ("", "", spec)
        probes.append(parse_probe(probe_status(url.strip()), host=label.strip()))
    probe = probes or None

    if args.json:
        printable = dict(matrix)
        printable["sources"] = {
            key: {
                **value,
                "last_seen": value["last_seen"].isoformat(timespec="seconds")
                if value["last_seen"]
                else None,
            }
            for key, value in matrix["sources"].items()
        }
        printable["unattributed"] = {
            **matrix["unattributed"],
            "last_seen": matrix["unattributed"]["last_seen"].isoformat(timespec="seconds")
            if matrix["unattributed"]["last_seen"]
            else None,
        }
        printable["probes"] = probe
        print(json.dumps(printable, indent=2, sort_keys=True, default=str))
        return 0

    print(render_markdown(matrix, probe))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
