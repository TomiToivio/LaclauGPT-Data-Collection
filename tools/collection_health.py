#!/usr/bin/env python3
"""Deterministic collection health report for the continuous AI26 collection.

This tool answers one question with measurements: *is the collection actually
running and is data arriving?* It does not interpret the corpus and it never
writes to it. The daily monitoring job runs it, then adds trends, sources, papers
and issues around this factual core.

Sources of truth, in this order:

1. the shared MongoDB (canonical records) — counts, newest capture per platform;
2. the local capture backends (`/status` on 127.0.0.1) — is the browser path up;
3. systemd **user** timers/services on this host — is the schedule armed;
4. the Laskin collection log over SSH — did the non-browser node tick.

Every section degrades to a named warning instead of failing the report: a report
that says "could not measure X" is useful; a crashed report is not.

Usage:
    .venv/bin/python tools/collection_health.py            # human-readable markdown
    .venv/bin/python tools/collection_health.py --json     # machine-readable
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent


def resolve_env_file() -> Path:
    """The deployment env file this report reads for the shared MongoDB URI (#542).

    The active study is AI26, so ``data/config/ai26-localhost.env`` is the canonical
    default; ``LACLAUGPT_ENV_FILE`` overrides it. The retired FI27 env file is kept only
    as a fallback for hosts that have not migrated it yet.
    """
    override = os.environ.get("LACLAUGPT_ENV_FILE")
    if override:
        return Path(override)
    for name in ("ai26-localhost.env", "ai26-noopunk.env", "fi27-noopunk.env"):
        candidate = REPO / "data" / "config" / name
        if candidate.is_file():
            return candidate
    return REPO / "data" / "config" / "ai26-localhost.env"


ENV_FILE = resolve_env_file()
# Private study configs live outside the public tree and must not be hardcoded:
# the public-tree policy rejects machine-specific personal paths. Resolve them
# from LACLAUGPT_PRIVATE_ROOT (the same variable the production units use) or
# from the operator's home, so the tool stays portable. A single study can still
# be pointed at one file for an unusual layout.
PRIVATE_ROOT = Path(
    os.environ.get("LACLAUGPT_PRIVATE_ROOT") or Path.home() / "repos" / "LaclauGPT-Private"
)
STUDY_CONFIGS = {
    "ai26": Path(
        os.environ.get(
            "LACLAUGPT_AI26_STUDY_CONFIG", PRIVATE_ROOT / "collection/ai26/ai26.private.yaml"
        )
    ),
}
BACKENDS = {"ai26": 8765}
EXPECTED_PLATFORMS = {"ai26": ("x", "rss", "tiktok", "instagram", "web")}
UNITS = ["ai26-capture.service", "ai26-eduskunta.timer"]
RETIRED_UNITS = [
    "fi27-capture.service",
    # The browser unit is separate from the capture backend and outlived it by 28 h against a dead
    # port: a live Firefox posting captures into nothing, with the failure inside the page rather than
    # in a service log (#740).
    "fi27-browser.service",
    "fi27-noopunk-collect.timer",
    "fi27-eduskunta.timer",
    "fi27-browser-sync.timer",
]
ARENAS = ("elites", "grassroots", "parliamentary", "unattributed")
#: Codes that mean "Finnish" / "Swedish" in a language field. Language is reported beside geography and
#: never converted into it: Finnish-language material is not necessarily Finnish-located (#738).
FINNISH_LANGUAGE_CODES = frozenset({"fi", "fin", "finnish", "suomi"})
SWEDISH_LANGUAGE_CODES = frozenset({"sv", "sve", "swe", "swedish", "svenska"})
#: Below this share of records carrying ``source.country``, the Finland column is marked unverified
#: instead of showing a zero that reads as "nothing Finnish was collected" (#738).
COUNTRY_COVERAGE_THRESHOLD_PCT = 50.0
LASKIN_WORKSPACE = os.environ.get(
    "LACLAUGPT_LASKIN_WORKSPACE", "/mnt/workspace/LaclauGPT-Data-Collection"
)
LASKIN_LOG = f"{LASKIN_WORKSPACE}/data/logs/ai26-laskin-collect.log"
LASKIN_HEALTH = f"{LASKIN_WORKSPACE}/data/status/ai26-laskin-collect.health.json"


def read_env(path: Path) -> dict[str, str]:
    """Parse a shell-style env file without sourcing it (values may be quoted)."""
    env: dict[str, str] = {}
    if not path.is_file():
        return env
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        env[key.strip()] = value.strip().strip("'\"")
    return env


def platform_coverage(
    project: str, rows: list[dict[str, Any]], warnings: list[str]
) -> list[dict[str, Any]]:
    """Expose silent strata without equating a missing capture with an outage.

    ``handoff_ready_24h`` is carried through so the ledger can distinguish
    ``fresh`` (bytes arrived) from ``analysis_ready`` (records the handoff
    index can serve): a source that captures volume but emits zero analysis
    candidates is a coverage gap, not a healthy stratum (#706).
    """
    by_platform = {str(row["platform"]).lower(): row for row in rows}
    coverage = []
    for platform in EXPECTED_PLATFORMS.get(project, ()):
        row = by_platform.get(platform)
        if not row or not row["records"]:
            state = "no_persisted_records"
        elif not row["last_24h"]:
            state = "no_capture_in_24h"
        else:
            state = "fresh"
        ready_24h = int(row.get("handoff_ready_24h") or 0) if row else 0
        safe = row or {}
        coverage.append(
            {
                "platform": platform,
                "state": state,
                "records": safe.get("records", 0),
                "last_24h": safe.get("last_24h", 0),
                "newly_24h": int(safe.get("newly_24h") or 0),
                "restamped_24h": int(safe.get("restamped_24h") or 0),
                "handoff_ready_24h": ready_24h,
                "newest_capture": safe.get("newest_capture"),
            }
        )
        if state != "fresh":
            warnings.append(f"{project}/{platform}: {state}; inspect source and browser coverage")
        elif safe.get("last_24h") and not ready_24h:
            warnings.append(
                f"{project}/{platform}: {safe['last_24h']} captured in 24h but 0 analysis-ready; "
                "recorded as systematically non-analysis-ready in the coverage ledger (#706)"
            )
    return coverage


def arena_coverage(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Aggregate observed sampling routes; never infer country from language or arena.

    ``source.country`` is stamped by very few sources, so a Finland count built from it can only be
    non-zero for the handful of rows that carry a country at all (#738). The language counts below are
    reported *beside* geography, not as a substitute for it: Finnish-language material is not
    Finnish-located, and Swedish-language Finnish material exists, so one must never be derived from
    the other. ``country_coverage_pct`` is what lets a reader see when the geography column is
    measuring its own sparsity rather than Finnish coverage.
    """
    result = [
        {
            "arena": arena,
            "global_records": 0,
            "global_last_24h": 0,
            "finland_records": 0,
            "finland_last_24h": 0,
            "unknown_country_records": 0,
            "known_country_records": 0,
            "fi_language_records": 0,
            "fi_language_last_24h": 0,
            "sv_language_records": 0,
            "sv_language_last_24h": 0,
            # Document language (`content.language`): the language of the text as recorded on the
            # content section — a separate measure from `source.language` (the source's own
            # language stamp), never a replacement for it and never geography (#350).
            "doc_language_known_records": 0,
            "fi_doc_language_records": 0,
            "fi_doc_language_last_24h": 0,
            "sv_doc_language_records": 0,
            "sv_doc_language_last_24h": 0,
        }
        for arena in ARENAS
    ]
    by_arena = {row["arena"]: row for row in result}
    for row in rows:
        key = row.get("_id") or {}
        target = by_arena.get(str(key.get("arena") or ""), by_arena["unattributed"])
        count, recent = row["records"], row["last_24h"]
        target["global_records"] += count
        target["global_last_24h"] += recent
        country = str(key.get("country") or "").strip().casefold()
        if country in {"fi", "fin", "finland", "suomi"}:
            target["finland_records"] += count
            target["finland_last_24h"] += recent
            target["known_country_records"] += count
        elif country in {"", "unknown", "unattributed"}:
            target["unknown_country_records"] += count
        else:
            target["known_country_records"] += count
        language = str(key.get("language") or "").strip().casefold()
        if language in FINNISH_LANGUAGE_CODES:
            target["fi_language_records"] += count
            target["fi_language_last_24h"] += recent
        elif language in SWEDISH_LANGUAGE_CODES:
            target["sv_language_records"] += count
            target["sv_language_last_24h"] += recent
        doc_language = str(key.get("doc_language") or "").strip().casefold()
        if doc_language:
            target["doc_language_known_records"] += count
        if doc_language in FINNISH_LANGUAGE_CODES:
            target["fi_doc_language_records"] += count
            target["fi_doc_language_last_24h"] += recent
        elif doc_language in SWEDISH_LANGUAGE_CODES:
            target["sv_doc_language_records"] += count
            target["sv_doc_language_last_24h"] += recent
    for row in result:
        recorded = row["global_records"]
        row["country_coverage_pct"] = (
            round(100 * row["known_country_records"] / recorded, 1) if recorded else 0.0
        )
        row["finland_verified"] = row["country_coverage_pct"] >= COUNTRY_COVERAGE_THRESHOLD_PCT
    return result


def out_of_contract_arenas(rows: list[dict[str, Any]]) -> dict[str, int]:
    """Arena values the contract does not define, with their counts (#707).

    `ai26-arenas-v1` names `elites`, `grassroots` and `parliamentary`; anything else falls into the
    `unattributed` row, so "we do not know this actor's arena" and "this source was labelled with a
    fourth arena nobody approved" were the same number. The values are reported by name here rather
    than folded away: a contract that is being violated silently is not a contract.
    """
    counts: dict[str, int] = {}
    for row in rows:
        value = str((row.get("_id") or {}).get("arena") or "")
        if value in ARENAS:
            continue
        counts[value] = counts.get(value, 0) + int(row["records"])
    return dict(sorted(counts.items(), key=lambda item: -item[1]))


def codebook_revision() -> dict[str, Any]:
    """The checked-out policy, not a claim about a deployed private config."""
    import yaml

    path = REPO / "configs" / "studies" / "ai26.collection-codebook.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return {
        "collection": data["version"],
        "arena_contract": data["arena_contract"]["version"],
        "scope": "repository_checkout",
    }


def measure_arena_coverage(coll: Any, capture: dict[str, Any], cutoff: datetime) -> dict[str, Any]:
    """Read-only aggregate counts, never emit source URLs or participant identifiers."""
    # Match the existing scalar handoff precedence, including empty strings.
    arena = {
        "$cond": [
            {"$in": [{"$ifNull": ["$arena", ""]}, [""]]},
            {
                "$cond": [
                    {"$in": [{"$ifNull": ["$source.raw_metadata.arena", ""]}, [""]]},
                    {
                        "$ifNull": [
                            {
                                "$getField": {
                                    "field": "arena",
                                    "input": {
                                        "$ifNull": [
                                            {"$arrayElemAt": ["$provenance.metadata", -1]},
                                            {},
                                        ]
                                    },
                                }
                            },
                            "",
                        ]
                    },
                    "$source.raw_metadata.arena",
                ]
            },
            "$arena",
        ]
    }
    rows = list(
        coll.aggregate(
            [
                {"$addFields": {"_captured": capture}},
                {
                    "$group": {
                        "_id": {
                            "arena": arena,
                            "country": "$source.country",
                            "language": "$source.language",
                            "doc_language": "$content.language",
                            "source_type": "$source.source_type",
                        },
                        "records": {"$sum": 1},
                        "last_24h": {"$sum": {"$cond": [{"$gte": ["$_captured", cutoff]}, 1, 0]}},
                    }
                },
            ],
            allowDiskUse=True,
        )
    )
    duplicates = list(
        coll.aggregate(
            [
                {"$match": {"source_url": {"$type": "string", "$ne": ""}}},
                {"$group": {"_id": "$source_url", "records": {"$sum": 1}}},
                {"$match": {"records": {"$gt": 1}}},
                {
                    "$group": {
                        "_id": None,
                        "duplicate_urls": {"$sum": 1},
                        "extra_records": {"$sum": {"$subtract": ["$records", 1]}},
                    }
                },
            ],
            allowDiskUse=True,
        )
    )
    return {
        "status": "measured",
        "arenas": arena_coverage(rows),
        "out_of_contract_arenas": out_of_contract_arenas(rows),
        "source_yield": [
            {
                "arena": row["_id"].get("arena") or "unattributed",
                "geography": (
                    "Finland"
                    if str(row["_id"].get("country") or "").casefold()
                    in {"fi", "fin", "finland", "suomi"}
                    else "unknown"
                    if not row["_id"].get("country")
                    else "other"
                ),
                "language": row["_id"].get("language") or "unknown",
                "source_type": row["_id"].get("source_type") or "unknown",
                "records": row["records"],
                "last_24h": row["last_24h"],
            }
            for row in rows
        ],
        "duplicate_urls": duplicates[0]["duplicate_urls"] if duplicates else 0,
        "extra_records": duplicates[0]["extra_records"] if duplicates else 0,
        "limitations": [
            "Global includes Finland and unknown geography; scalar arena is sampling provenance.",
            "Stored URL equality only; inaccessible sources and duplicate capture attempts require source logs.",
        ],
    }


def mongo_section(warnings: list[str]) -> dict[str, Any]:
    env = read_env(ENV_FILE)
    uri = env.get("LACLAUGPT_MONGODB_URI") or env.get("MONGODB_URI")
    database = env.get("LACLAUGPT_MONGODB_DATABASE", "laclaugpt")
    if not uri:
        warnings.append(f"no MongoDB URI in {ENV_FILE}; corpus counts unavailable")
        return {}
    try:
        from pymongo import MongoClient

        client = MongoClient(uri, serverSelectionTimeoutMS=8000)
        db = client[database]
        names = set(db.list_collection_names())
    except Exception as exc:  # pragma: no cover - environment dependent
        warnings.append(f"shared MongoDB unreachable: {type(exc).__name__}")
        return {}

    out: dict[str, Any] = {
        "database": database,
        "collections": sorted(n for n in names if n.endswith("__records")),
    }
    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
    for project in STUDY_CONFIGS:
        name = f"{project}__records"
        if name not in names:
            out[project] = {"present": False}
            warnings.append(f"{name} does not exist in the shared database yet")
            continue
        coll = db[name]
        capture = {
            "$max": {
                "$map": {
                    "input": {"$ifNull": ["$provenance.captured_at", []]},
                    "as": "t",
                    "in": {"$toDate": "$$t"},
                }
            }
        }
        first_capture = {
            "$min": {
                "$map": {
                    "input": {"$ifNull": ["$provenance.captured_at", []]},
                    "as": "t",
                    "in": {"$toDate": "$$t"},
                }
            }
        }
        pipeline = [
            {"$addFields": {"_captured": capture, "_first_captured": first_capture}},
            {
                "$group": {
                    "_id": {"platform": "$source.platform"},
                    "records": {"$sum": 1},
                    "newest_capture": {"$max": "$_captured"},
                    "last_24h": {"$sum": {"$cond": [{"$gte": ["$_captured", cutoff]}, 1, 0]}},
                    # #706: a record whose latest provenance stamp is inside the
                    # window may have been merely re-stamped by a backfill; only a
                    # first capture inside the window is newly collected.
                    "newly_24h": {
                        "$sum": {"$cond": [{"$gte": ["$_first_captured", cutoff]}, 1, 0]}
                    },
                    "handoff_ready_24h": {
                        "$sum": {
                            "$cond": [
                                {
                                    "$and": [
                                        {"$gte": ["$_captured", cutoff]},
                                        {"$eq": ["$handoff.status", "ready"]},
                                    ]
                                },
                                1,
                                0,
                            ]
                        }
                    },
                }
            },
            {"$sort": {"records": -1}},
        ]
        rows = []
        for row in coll.aggregate(pipeline, allowDiskUse=True):
            newest = row.get("newest_capture")
            rows.append(
                {
                    "platform": (row["_id"] or {}).get("platform") or "",
                    "records": row["records"],
                    "last_24h": row["last_24h"],
                    "newly_24h": row["newly_24h"],
                    "restamped_24h": row["last_24h"] - row["newly_24h"],
                    "handoff_ready_24h": row["handoff_ready_24h"],
                    "newest_capture": newest.isoformat(timespec="seconds")
                    if isinstance(newest, datetime)
                    else None,
                }
            )
        handoff_gaps: list[dict[str, Any]] = []
        try:
            gap_pipeline = [
                {"$match": {"handoff.status": {"$ne": "ready"}}},
                {"$addFields": {"_captured": capture}},
                {"$match": {"_captured": {"$gte": cutoff}}},
                {
                    "$group": {
                        "_id": {"platform": "$source.platform", "reason": "$handoff.reason"},
                        "records": {"$sum": 1},
                    }
                },
                {"$sort": {"records": -1}},
            ]
            for gap in coll.aggregate(gap_pipeline, allowDiskUse=True):
                platform = str((gap["_id"] or {}).get("platform") or "")
                reason = str((gap["_id"] or {}).get("reason") or "unknown")
                handoff_gaps.append(
                    {"platform": platform, "reason": reason, "records": gap["records"]}
                )
        except Exception as exc:
            warnings.append(f"{project} handoff-gap analysis unavailable: {type(exc).__name__}")
        newest_all = max((r["newest_capture"] or "" for r in rows), default="")
        age_hours = None
        if newest_all:
            try:
                newest_dt = datetime.fromisoformat(newest_all)
                if newest_dt.tzinfo is None:
                    # MongoDB returns naive UTC datetimes; compare in UTC, never local time.
                    newest_dt = newest_dt.replace(tzinfo=timezone.utc)
                age_hours = round(
                    (datetime.now(timezone.utc) - newest_dt).total_seconds() / 3600, 1
                )
            except ValueError:
                pass
        out[project] = {
            "present": True,
            "total": sum(r["records"] for r in rows),
            "last_24h": sum(r["last_24h"] for r in rows),
            "newly_captured_24h": sum(r["newly_24h"] for r in rows),
            "restamped_24h": sum(r["restamped_24h"] for r in rows),
            "handoff_ready_24h": sum(r["handoff_ready_24h"] for r in rows),
            "handoff_gaps_24h": handoff_gaps,
            "newest_capture": newest_all or None,
            "newest_age_hours": age_hours,
            "platforms": rows,
            "expected_platform_coverage": platform_coverage(project, rows, warnings),
        }
        try:
            out[project]["arena_coverage"] = measure_arena_coverage(coll, capture, cutoff)
        except Exception as exc:
            out[project]["arena_coverage"] = {"status": "unverified"}
            warnings.append(f"{project} arena coverage unavailable: {type(exc).__name__}")
    client.close()
    return out


def backend_section(warnings: list[str]) -> dict[str, Any]:
    import urllib.error
    import urllib.request

    out: dict[str, Any] = {}
    for project, port in BACKENDS.items():
        url = f"http://127.0.0.1:{port}/status"
        try:
            with urllib.request.urlopen(url, timeout=6) as response:
                data = json.loads(response.read().decode())
            if data.get("study") != project or data.get("active") is not True:
                warnings.append(f"{project} backend is inactive or has a different study")
            if not (data.get("stats") or {}).get("captures"):
                warnings.append(f"{project} backend reports no captures in its current session")
            out[project] = {
                "port": port,
                "study": data.get("study"),
                "active": data.get("active"),
                "run_id": data.get("run_id"),
                "captures": (data.get("stats") or {}).get("captures"),
                "seen_total": data.get("seen_total"),
                "distributed": data.get("distributed"),
            }
        except (urllib.error.URLError, OSError, ValueError) as exc:
            out[project] = {"port": port, "error": type(exc).__name__}
            warnings.append(f"{project} capture backend on :{port} is not answering")
    return out


def unit_section(warnings: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for unit in UNITS + RETIRED_UNITS:
        try:
            state = subprocess.run(
                ["systemctl", "--user", "is-active", unit],
                capture_output=True,
                text=True,
                timeout=10,
            ).stdout.strip()
            enabled = subprocess.run(
                ["systemctl", "--user", "is-enabled", unit],
                capture_output=True,
                text=True,
                timeout=10,
            ).stdout.strip()
            out[unit] = {"active": state, "enabled": enabled}
            if unit in RETIRED_UNITS:
                if state == "active" or enabled == "enabled":
                    warnings.append(f"retired {unit} is still active or enabled")
            elif unit.endswith(".timer") and enabled not in {"enabled", "static"}:
                warnings.append(f"{unit} is not enabled (state: {state or 'unknown'})")
        except (OSError, subprocess.SubprocessError) as exc:
            out[unit] = {"error": type(exc).__name__}
    return out


def window_section(warnings: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for project, path in STUDY_CONFIGS.items():
        if not path.is_file():
            warnings.append(f"{project} study config missing at {path}")
            continue
        try:
            import yaml

            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            window = data.get("window") or {}
            end = window.get("end")
            if end is None or str(end).strip().lower() in {"none", "null", ""}:
                # An open-ended window is the intended production state: there is no
                # expiry date to count down to and no expiry warning to emit.
                out[project] = {
                    "start": str(window.get("start")),
                    "end": "open-ended",
                    "days_remaining": None,
                }
                continue
            end_date = end if isinstance(end, date) else date.fromisoformat(str(end))
            out[project] = {
                "start": str(window.get("start")),
                "end": str(end_date),
                "days_remaining": (end_date - date.today()).days,
            }
            if (end_date - date.today()).days < 60:
                warnings.append(
                    f"{project} collection window ends {end_date} "
                    f"({(end_date - date.today()).days} days) — continuous collection needs an open-ended window"
                )
        except Exception as exc:
            out[project] = {"error": f"{type(exc).__name__}: {exc}"}
    return out


def laskin_section(warnings: list[str]) -> dict[str, Any]:
    try:
        tail = subprocess.run(
            [
                "ssh",
                "-o",
                "BatchMode=yes",
                "-o",
                "ConnectTimeout=10",
                "Laskin",
                f"tail -c 4000 {LASKIN_LOG}",
            ],
            capture_output=True,
            text=True,
            timeout=40,
        )
        health = subprocess.run(
            [
                "ssh",
                "-o",
                "BatchMode=yes",
                "-o",
                "ConnectTimeout=10",
                "Laskin",
                f"cat {LASKIN_HEALTH}",
            ],
            capture_output=True,
            text=True,
            timeout=40,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        warnings.append(f"Laskin log unreadable: {type(exc).__name__}")
        return {}
    if tail.returncode != 0:
        warnings.append("Laskin collection log unreadable over SSH")
        return {}
    lines = [line for line in tail.stdout.splitlines() if line.strip()]
    last_end = next((line for line in reversed(lines) if "collection end" in line), None)
    last_start = next((line for line in reversed(lines) if "collection start" in line), None)
    summary = None
    for line in reversed(lines):
        if line.startswith("{"):
            try:
                summary = json.loads(line)
                break
            except ValueError:
                continue
    out: dict[str, Any] = {"last_start": last_start, "last_end": last_end}
    if summary:
        out["last_cycle"] = {
            key: summary.get(key)
            for key in (
                "status",
                "records_new",
                "records_synced",
                "non_browser_records_collected",
                "errors",
            )
        }
    if last_end and "runner_status=" in last_end:
        warnings.append(f"Laskin tick ended non-zero: {last_end.split('runner_status=')[-1][:40]}")
    if "failed closed" in tail.stdout:
        warnings.append("Laskin runtime guard failed closed in the last 4000 bytes of its log")
    if health.returncode == 0 and health.stdout.strip():
        try:
            out["health_file"] = json.loads(health.stdout)
        except ValueError:
            out["health_file_raw"] = health.stdout.strip()[:300]
    return out


def build_report() -> dict[str, Any]:
    warnings: list[str] = []
    try:
        revisions = codebook_revision()
    except (OSError, KeyError, ValueError):
        revisions = {"scope": "unverified"}
    report = {
        "codebook_revisions": revisions,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "host": "NooPunk",
        "corpus": mongo_section(warnings),
        "backends": backend_section(warnings),
        "units": unit_section(warnings),
        "windows": window_section(warnings),
        "laskin": laskin_section(warnings),
        "warnings": warnings,
    }
    return report


def render_markdown(report: dict[str, Any]) -> str:
    lines = [f"## Collection health (measured {report['generated_at']}, {report['host']})", ""]
    corpus = report["corpus"]
    if corpus:
        lines += [
            "| project | records | last 24h | newly | re-stamped | handoff ready | newest capture | age (h) |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
        for project in STUDY_CONFIGS:
            row = corpus.get(project) or {}
            if not row.get("present"):
                lines.append(f"| {project} | _no collection_ | – | – | – | – | – | – |")
                continue
            lines.append(
                f"| {project} | {row['total']} | {row['last_24h']} | "
                f"{row.get('newly_captured_24h', row['last_24h'])} | "
                f"{row.get('restamped_24h', 0)} | {row.get('handoff_ready_24h', 0)} | "
                f"{row['newest_capture'] or '–'} | {row['newest_age_hours']} |"
            )
        for project in STUDY_CONFIGS:
            platform_rows = (corpus.get(project) or {}).get("platforms") or []
            if platform_rows:
                detail = ", ".join(
                    f"{r['platform'] or '?'}={r['records']} "
                    f"(new {r.get('newly_24h', 0)}/ready {r.get('handoff_ready_24h', 0)})"
                    for r in platform_rows
                )
                lines.append(f"\n- **{project}** by platform: {detail}")
            coverage = (corpus.get(project) or {}).get("expected_platform_coverage") or []
            for row in coverage:
                lines.append(
                    f"  - {row['platform']}: {row['state']} · "
                    f"{row['last_24h']} in 24h (new {row['newly_24h']}, "
                    f"re-stamped {row['restamped_24h']}, handoff-ready {row['handoff_ready_24h']})"
                    f" · newest {row['newest_capture'] or '–'}"
                )
            gaps = (corpus.get(project) or {}).get("handoff_gaps_24h") or []
            if gaps:
                gap_detail = ", ".join(
                    f"{g['platform'] or '?'}: {g['reason']}={g['records']}" for g in gaps
                )
                lines.append(f"  - handoff gaps in 24h: {gap_detail}")
    revisions = report.get("codebook_revisions", {})
    lines += ["", f"Codebook revisions: {json.dumps(revisions)}"]
    arena = (corpus.get("ai26") or {}).get("arena_coverage") or {}
    if arena.get("status") == "measured":
        lines += [
            "",
            "| arena | global | Finland | unknown country | fi lang | sv lang | global 24h "
            "| Finland 24h | fi 24h | doc fi | doc sv |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
        for row in arena["arenas"]:
            finland = row["finland_records"]
            if row["global_records"] and not row["finland_verified"]:
                finland = f"{finland} (unverified)"
            lines.append(
                f"| {row['arena']} | {row['global_records']} | {finland} | "
                f"{row['unknown_country_records']} | {row['fi_language_records']} | "
                f"{row['sv_language_records']} | {row['global_last_24h']} | "
                f"{row['finland_last_24h']} | {row['fi_language_last_24h']} | "
                f"{row['fi_doc_language_records']} | {row['sv_doc_language_records']} |"
            )
        # An arena with no records is absent, not misleading: only an arena that has something to count
        # can be marked unverified (#738).
        unverified = [
            row for row in arena["arenas"] if row["global_records"] and not row["finland_verified"]
        ]
        if unverified:
            coverage = ", ".join(
                f"{row['arena']} {row['country_coverage_pct']}%" for row in unverified
            )
            lines.append(
                f"Geography is **unverified** for: {coverage} of records carry `source.country` "
                f"(threshold {COUNTRY_COVERAGE_THRESHOLD_PCT:.0f}%). The Finland column counts only "
                "rows stamped with a country and must not be read as Finnish coverage; the `fi lang` "
                "column is language, not location (#738)."
            )
        else:
            lines.append(
                "Geography: `source.country` coverage above the reporting threshold in every arena "
                "(#738)."
            )
        outside = arena.get("out_of_contract_arenas") or {}
        if outside:
            shown = ", ".join(f"`{value or '<empty>'}`={count}" for value, count in outside.items())
            lines.append(
                f"Out-of-contract arena values, counted under `unattributed` and not folded away: "
                f"{shown} — these are not in `ai26-arenas-v1` (#707)."
            )
        lines.append(
            f"Duplicate stored URLs: {arena['duplicate_urls']}; extra rows: {arena['extra_records']}."
        )
        lines.extend(arena["limitations"])
    else:
        lines.append("AI26 arena coverage: unverified.")
    lines += ["", "| unit | active | enabled |", "| --- | --- | --- |"]
    for unit, state in report["units"].items():
        lines.append(f"| {unit} | {state.get('active', '?')} | {state.get('enabled', '?')} |")
    lines += [
        "",
        "| backend | port | study | active | captures |",
        "| --- | --- | --- | --- | --- |",
    ]
    for project, state in report["backends"].items():
        lines.append(
            f"| {project} | {state.get('port')} | {state.get('study', 'error')} | "
            f"{state.get('active', '?')} | {state.get('captures', '?')} |"
        )
    windows = report["windows"]
    if windows:
        lines += ["", "| study window | start | end | days left |", "| --- | --- | --- | --- |"]
        for project, window in windows.items():
            days_left = window.get("days_remaining", "?")
            if days_left is None:
                days_left = "—"
            lines.append(
                f"| {project} | {window.get('start', '?')} | {window.get('end', '?')} | "
                f"{days_left} |"
            )
    laskin = report["laskin"]
    if laskin:
        lines += [
            "",
            f"- Laskin last start: `{laskin.get('last_start')}`",
            f"- Laskin last end: `{laskin.get('last_end')}`",
        ]
        if laskin.get("last_cycle"):
            lines.append(
                f"- Laskin last cycle: `{json.dumps(laskin['last_cycle'], ensure_ascii=False)}`"
            )
    if report["warnings"]:
        lines += ["", "### Warnings", ""] + [f"- {w}" for w in report["warnings"]]
    else:
        lines += ["", "No warnings: every measured surface answered."]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="emit JSON instead of markdown")
    args = parser.parse_args()
    report = build_report()
    print(
        json.dumps(report, indent=2, ensure_ascii=False) if args.json else render_markdown(report)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
