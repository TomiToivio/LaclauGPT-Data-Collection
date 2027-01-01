#!/usr/bin/env python3
"""Cyborg Anthropologist: bounded CLI for discovery, ingestion, source registration, field reports.

Every operation is idempotent and auditable; nothing here is free-form. The Hermes role skill calls
these commands and reads their JSON, so the agent never writes to the corpus directly.

    # what the registered sources are currently saying about a topic
    python scripts/cyborg_anthropologist.py discover --topic "data centre" --arena grassroots

    # ingest specific URLs into the canonical corpus (dry run first)
    python scripts/cyborg_anthropologist.py submit --url https://example.org/statement --apply

    # register a verified recurring source (dry run first)
    python scripts/cyborg_anthropologist.py register --kind feed \
        --field name=Example --field feed_url=https://example.org/feed.xml \
        --field arena=elites --field source_family="policy analysis" --reason "..." --apply

    # write today's field report from a JSON note file
    python scripts/cyborg_anthropologist.py report --notes notes.json --apply
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from laclaugpt_data_collection.agents.cyborg_anthropologist import (  # noqa: E402
    CONTRACT_VERSION,
    AgentToolError,
    FieldReport,
    build_markdown,
    canonical_url,
    inventory_snapshot,
    register_source,
)
from laclaugpt_data_collection.agents.cyborg_anthropologist import (  # noqa: E402
    discover as _discover,
)
from laclaugpt_data_collection.agents.daily_run import (  # noqa: E402
    DailyWindow,
    run_daily,
)

DEFAULT_INVENTORY = Path(
    os.environ.get("LACLAUGPT_AI26_SOURCE_INVENTORY", "data/config/ai26.sources.toml")
)
FIELD_REPORTS = "ai26__field_reports"

#: The only study the canonical submit path may write into. FI27 was retired into AI26 on
#: 2026-12-08 (owner decision #614; #651/#629). A shell that still sources an FI27 env file
#: would otherwise write agent submissions into the retired ``fi27__records`` namespace
#: silently (#542): the CLI printed ``inserted`` with no indication of the project.
ACTIVE_STUDY = "ai26"


def _active_study_settings() -> Any:
    """Settings for a canonical write, refusing a retired or unknown study (#542)."""
    from laclaugpt_data_collection.config import Settings

    settings = Settings()
    project = str(getattr(settings, "project_id", "") or "")
    if project != ACTIVE_STUDY:
        raise SystemExit(
            f"refused: canonical submit targets project {project!r}; only {ACTIVE_STUDY!r} "
            "is an active collection (FI27 was retired on 2026-12-08). Source the AI26 env "
            "file (e.g. data/config/ai26-localhost.env) and retry."
        )
    return settings


def _db() -> Any:
    from pymongo import MongoClient

    uri = os.environ.get("LACLAUGPT_MONGODB_URI")
    database = os.environ.get("LACLAUGPT_MONGODB_DATABASE")
    if not uri or not database:
        raise SystemExit("LACLAUGPT_MONGODB_URI and LACLAUGPT_MONGODB_DATABASE must be set")
    return MongoClient(uri)[database]


def _statement_builder():
    """The same canonical builder the #508 backfill uses: one identity rule for curated URLs."""
    path = ROOT / "scripts" / "backfill_ai26_statements.py"
    spec = importlib.util.spec_from_file_location("backfill_statements", path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    sys.modules["backfill_statements"] = module
    spec.loader.exec_module(module)
    return module


def _cmd_discover(args: argparse.Namespace) -> int:
    db = _db()
    known = {
        str(row.get("source_url") or "")
        for row in db["ai26__records"].find(
            {"project_id": args.project_id, "source.platform": "rss"}, {"source_url": 1}
        )
    }
    candidates = _discover(
        inventory_path=args.inventory,
        topics=args.topic,
        arena=args.arena,
        limit=args.limit,
        known_urls=known,
        max_age_days=args.max_age_days,
    )
    print(
        json.dumps(
            {
                "contract_version": CONTRACT_VERSION,
                "operation": "collection.discover",
                "topics": args.topic,
                "arena": args.arena,
                "candidates": [candidate.to_dict() for candidate in candidates],
                "counts": {
                    "candidates": len(candidates),
                    "new": sum(1 for candidate in candidates if not candidate.already_in_corpus),
                    "already_in_corpus": sum(
                        1 for candidate in candidates if candidate.already_in_corpus
                    ),
                },
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def _fetch(url: str, workdir: Path) -> dict[str, Any]:
    builder = _statement_builder()
    return builder.extract(url, workdir)


def _cmd_submit(args: argparse.Namespace) -> int:
    builder = _statement_builder()
    store = None
    if args.apply:
        from laclaugpt_data_collection.factory import build_record_store

        store = build_record_store(_active_study_settings())
    workdir = Path(args.workdir or (ROOT / "data" / "ai26" / "statements"))
    workdir.mkdir(parents=True, exist_ok=True)

    results: list[dict[str, Any]] = []
    for url in args.url:
        target = canonical_url(url)
        record: dict[str, Any] = {"url": target}
        try:
            fetched = _fetch(target, workdir)
            if not fetched["text"].strip():
                raise AgentToolError("fetched page had no extractable text")
            published = str(fetched["page_meta"].get("published") or "")
            if args.earliest and published and published[:10] < args.earliest:
                record.update(
                    status="background_only",
                    reason=f"published {published[:10]} is before the AI26 date boundary {args.earliest}",
                )
                results.append(record)
                continue
            entry = {
                "id": f"agent:{hashlib.sha256(target.encode()).hexdigest()[:16]}",
                "url": target,
                "title": str(fetched["page_meta"].get("title") or ""),
                "actor": str(fetched["page_meta"].get("author") or ""),
                "lang": args.lang,
                "region": args.region,
                "arena": args.arena,
                "kind": args.kind,
                "published": published,
                "note": f"discovered_by={args.discovered_by}",
            }
            fetched["extra"] = {
                **fetched.get("extra", {}),
                "retrieval_method": "agent-submit",
                "text_coverage": "full_text",
                "discovered_by": args.discovered_by,
            }
            record.update(chars=len(fetched["text"]), title=entry["title"], published=published)
            if store is None:
                record["status"] = "dry-run"
            else:
                stored = builder.build_record(entry, fetched)
                inserted = store.upsert(stored)
                record["status"] = "inserted" if inserted else "present"
                record["record_id"] = stored.source_native_ids.get("statement_id", "")
        except Exception as exc:  # noqa: BLE001 - one bad URL must not stop the batch
            record.update(status="failed", reason=f"{type(exc).__name__}: {str(exc)[:180]}")
        results.append(record)
        print(json.dumps(record, ensure_ascii=False))

    summary = {
        "operation": "collection.submit_urls",
        "contract_version": CONTRACT_VERSION,
        "targets": len(results),
        "inserted": sum(1 for item in results if item["status"] == "inserted"),
        "present": sum(1 for item in results if item["status"] == "present"),
        "failed": sum(1 for item in results if item["status"] == "failed"),
        "background_only": sum(1 for item in results if item["status"] == "background_only"),
        "applied": bool(args.apply),
    }
    print(json.dumps({"summary": summary}, ensure_ascii=False))
    return 0 if summary["failed"] == 0 else 1


def _cmd_register(args: argparse.Namespace) -> int:
    fields = {}
    for pair in args.field:
        if "=" not in pair:
            raise SystemExit(f"--field expects key=value, got {pair!r}")
        key, value = pair.split("=", 1)
        fields[key.strip()] = value.strip()
    result = register_source(
        inventory_path=args.inventory,
        audit_path=Path(args.audit),
        kind=args.kind,
        fields=fields,
        reason=args.reason,
        owned_by=args.owned_by,
        apply=args.apply,
    )
    result["operation"] = "collection.register_source"
    result["contract_version"] = CONTRACT_VERSION
    result["inventory"] = str(args.inventory)
    result["inventory_counts"] = inventory_snapshot(args.inventory)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def _cmd_report(args: argparse.Namespace) -> int:
    notes = json.loads(Path(args.notes).read_text(encoding="utf-8"))
    end = notes.get("window_end") or datetime.now(timezone.utc).isoformat(timespec="seconds")
    start = notes.get("window_start") or (
        datetime.fromisoformat(end.replace("Z", "+00:00")) - timedelta(days=1)
    ).isoformat(timespec="seconds")
    report = FieldReport(
        project_id=args.project_id,
        window_start=start,
        window_end=end,
        observations=list(notes.get("observations") or []),
        candidates=list(notes.get("candidates") or []),
        ingested=list(notes.get("ingested") or []),
        registrations=list(notes.get("registrations") or []),
        blind_spots=list(notes.get("blind_spots") or []),
        searches=list(notes.get("searches") or []),
        uncertainties=list(notes.get("uncertainties") or []),
    )
    document = report.to_document()
    document["markdown"] = build_markdown(report)
    document["inventory_counts"] = inventory_snapshot(args.inventory)
    if args.apply:
        db = _db()
        db[FIELD_REPORTS].update_one({"id": document["id"]}, {"$set": document}, upsert=True)
        document["stored"] = True
    else:
        document["stored"] = False
    print(json.dumps(document, ensure_ascii=False, indent=2))
    return 0


def _cmd_daily(args: argparse.Namespace) -> int:
    """One bounded daily pass: discover, ingest, optionally register, always report.

    Idempotent per window: running it twice for the same day returns the first result instead of
    writing a second report, and a run without agent capacity is persisted as deferred with a retry
    time rather than being reported as if it had happened.
    """
    db = _db()
    end = (
        datetime.fromisoformat(args.window_end.replace("Z", "+00:00"))
        if args.window_end
        else datetime.now(timezone.utc)
    )
    window = DailyWindow(end=end, days=args.window_days)
    builder = _statement_builder()

    def discover(window: DailyWindow):
        known = {
            str(row.get("source_url") or "")
            for row in db["ai26__records"].find(
                {"project_id": args.project_id, "source.platform": "rss"}, {"source_url": 1}
            )
        }
        candidates = _discover(
            inventory_path=args.inventory,
            topics=args.topic,
            arena=args.arena,
            limit=args.limit,
            known_urls=known,
            max_age_days=args.max_age_days,
        )
        return [candidate.to_dict() for candidate in candidates if not candidate.already_in_corpus]

    def submit(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
        outcomes: list[dict[str, Any]] = []
        store = None
        if args.apply:
            from laclaugpt_data_collection.factory import build_record_store

            store = build_record_store(_active_study_settings())
        workdir = Path(args.workdir or (ROOT / "data" / "ai26" / "statements"))
        workdir.mkdir(parents=True, exist_ok=True)
        for candidate in candidates[: args.max_submit]:
            url = canonical_url(str(candidate.get("url") or ""))
            outcome: dict[str, Any] = {"url": url}
            try:
                fetched = builder.extract(url, workdir)
                if not fetched["text"].strip():
                    raise ValueError("no extractable text")
                entry = {
                    "id": f"agent:{hashlib.sha256(url.encode()).hexdigest()[:16]}",
                    "url": url,
                    "title": str(fetched["page_meta"].get("title") or ""),
                    "actor": str(fetched["page_meta"].get("author") or ""),
                    "lang": str(fetched["page_meta"].get("language") or ""),
                    "region": args.region,
                    "arena": str(candidate.get("arena") or args.arena),
                    "kind": "web_page",
                    "published": str(fetched["page_meta"].get("published") or ""),
                    "note": "discovered_by=cyborg_anthropologist",
                }
                fetched["extra"] = {
                    **fetched.get("extra", {}),
                    "retrieval_method": "agent-submit",
                    "text_coverage": "full_text",
                    "discovered_by": "cyborg_anthropologist",
                }
                outcome["chars"] = len(fetched["text"])
                if store is None:
                    outcome["status"] = "dry-run"
                else:
                    stored = builder.build_record(entry, fetched)
                    outcome["status"] = "inserted" if store.upsert(stored) else "present"
            except Exception as exc:  # noqa: BLE001 - one URL must not stop the day
                outcome.update(status="failed", reason=f"{type(exc).__name__}: {str(exc)[:160]}")
            outcomes.append(outcome)
        return outcomes

    def register(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not args.register_feed:
            return []
        result = register_source(
            inventory_path=args.inventory,
            audit_path=Path(args.audit),
            kind="feed",
            fields={
                "name": args.register_name or "agent_registered",
                "feed_url": args.register_feed,
                "arena": args.register_arena or args.arena or "elites",
                "source_family": args.register_family or "discovered by the cyborg anthropologist",
            },
            reason=args.register_reason or "recurring source surfaced during daily discovery",
            owned_by=args.register_owned_by,
            apply=args.apply,
        )
        return [result]

    def report(notes: dict[str, Any]) -> str:
        from laclaugpt_data_collection.agents.cyborg_anthropologist import (
            FieldReport,
            build_markdown,
        )

        document = FieldReport(
            project_id=args.project_id,
            window_start=str(notes["window_start"]),
            window_end=str(notes["window_end"]),
            observations=list(args.observation or []),
            candidates=list(notes.get("candidates") or []),
            ingested=list(notes.get("ingested") or []),
            registrations=list(notes.get("registrations") or []),
            blind_spots=list(args.blind_spot or []),
            searches=[f"topic:{topic}" for topic in args.topic],
            uncertainties=list(notes.get("errors") or []),
        ).to_document()
        document["markdown"] = build_markdown(
            FieldReport(
                project_id=args.project_id,
                window_start=str(notes["window_start"]),
                window_end=str(notes["window_end"]),
                observations=list(args.observation or []),
                candidates=list(notes.get("candidates") or []),
                ingested=list(notes.get("ingested") or []),
                registrations=list(notes.get("registrations") or []),
                blind_spots=list(args.blind_spot or []),
            )
        )
        if args.apply:
            db["ai26__field_reports"].update_one(
                {"id": document["id"]}, {"$set": document}, upsert=True
            )
        return document["id"]

    result = run_daily(
        project_id=args.project_id,
        window=window,
        tasks=db["ai26__agent_runs"],
        discover=discover,
        submit=submit,
        register=register,
        report=report,
        apply=args.apply,
        capacity_available=not args.no_capacity,
    )
    print(json.dumps(result.to_document(), indent=2, ensure_ascii=False))
    return 0 if result.status in {"done", "deferred"} else 1


class _StoreBatchMetadataOnce(argparse.Action):
    """Reject repeated scalar options rather than silently using the final value."""

    def __call__(self, parser, namespace, values, option_string=None):
        seen = getattr(namespace, "_batch_metadata_seen", frozenset())
        if self.dest in seen:
            parser.error(
                f"{option_string} may only be specified once; all URLs share the "
                "same metadata. Submit separate batches for different metadata."
            )
        setattr(namespace, "_batch_metadata_seen", seen | {self.dest})
        setattr(namespace, self.dest, values)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--project-id", default="ai26")
    parser.add_argument("--inventory", type=Path, default=DEFAULT_INVENTORY)
    parser.add_argument("--audit", default=str(Path("data/config/ai26_agent_audit.jsonl")))
    sub = parser.add_subparsers(dest="command", required=True)

    p_discover = sub.add_parser("discover", help="scan registered feeds for a topic")
    p_discover.add_argument("--topic", action="append", required=True)
    p_discover.add_argument("--arena", choices=["elites", "grassroots", "parliamentary"])
    p_discover.add_argument("--limit", type=int, default=20)
    p_discover.add_argument("--max-age-days", type=int, default=3)
    p_discover.set_defaults(func=_cmd_discover)

    p_submit = sub.add_parser("submit", help="ingest specific URLs into the canonical corpus")
    p_submit.add_argument("--url", action="append", required=True)
    p_submit.add_argument(
        "--arena",
        action=_StoreBatchMetadataOnce,
        default="",
        choices=["", "elites", "grassroots", "parliamentary"],
    )
    p_submit.add_argument("--region", action=_StoreBatchMetadataOnce, default="")
    p_submit.add_argument("--lang", action=_StoreBatchMetadataOnce, default="")
    p_submit.add_argument("--kind", action=_StoreBatchMetadataOnce, default="web_page")
    p_submit.add_argument(
        "--earliest", action=_StoreBatchMetadataOnce, default="", help="Earliest accepted date (ISO format)"
    )
    p_submit.add_argument(
        "--discovered-by", action=_StoreBatchMetadataOnce, default="cyborg_anthropologist"
    )
    p_submit.add_argument("--workdir", default="")
    p_submit.add_argument("--apply", action="store_true")
    p_submit.set_defaults(func=_cmd_submit)

    p_register = sub.add_parser("register", help="register a verified recurring source")
    p_register.add_argument("--kind", required=True)
    p_register.add_argument("--field", action="append", default=[], help="key=value (repeatable)")
    p_register.add_argument("--reason", required=True)
    p_register.add_argument("--owned-by", default="")
    p_register.add_argument("--apply", action="store_true")
    p_register.set_defaults(func=_cmd_register)

    p_daily = sub.add_parser("daily", help="one idempotent daily pass: discover, ingest, report")
    p_daily.add_argument("--topic", action="append", required=True)
    p_daily.add_argument("--arena", choices=["elites", "grassroots", "parliamentary"])
    p_daily.add_argument("--limit", type=int, default=20)
    p_daily.add_argument("--max-age-days", type=int, default=3)
    p_daily.add_argument("--max-submit", type=int, default=10)
    p_daily.add_argument("--window-days", type=int, default=1)
    p_daily.add_argument("--window-end", default="", help="ISO timestamp; default now (UTC)")
    p_daily.add_argument("--region", default="")
    p_daily.add_argument("--observation", action="append", default=[])
    p_daily.add_argument("--blind-spot", action="append", default=[])
    p_daily.add_argument(
        "--register-feed", default="", help="verified feed URL to register this run"
    )
    p_daily.add_argument("--register-name", default="")
    p_daily.add_argument(
        "--register-arena", default="", choices=["", "elites", "grassroots", "parliamentary"]
    )
    p_daily.add_argument("--register-family", default="")
    p_daily.add_argument("--register-reason", default="")
    p_daily.add_argument("--register-owned-by", default="")
    p_daily.add_argument("--no-capacity", action="store_true", help="simulate a deferred run")
    p_daily.add_argument("--workdir", default="")
    p_daily.add_argument("--apply", action="store_true")
    p_daily.set_defaults(func=_cmd_daily)

    p_report = sub.add_parser("report", help="write the field report from a notes file")
    p_report.add_argument("--notes", required=True)
    p_report.add_argument("--apply", action="store_true")
    p_report.set_defaults(func=_cmd_report)

    args = parser.parse_args(argv)
    # A relative inventory path means "the one this checkout deploys", not "relative to wherever the
    # operator happened to start the command".
    if not Path(args.inventory).is_absolute():
        args.inventory = ROOT / args.inventory
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
