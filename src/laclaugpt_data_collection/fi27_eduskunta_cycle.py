"""FI27 parliamentary (Eduskunta) collection cycle on NooPunk — issue #614.

The FI27 RSS worker only polls feeds. Parliamentary speech is first-party
political communication that no feed publishes, so this cycle runs the existing
Eduskunta quick-search collector (``collectors.eduskunta.scan_speeches``) over a
rotating subset of the FI27 codebook's Finnish discovery terms and writes what
the shared store does not hold yet through the same distributed capture sink the
RSS worker uses. It is a scheduler for an existing collector, not a fork of it.

Bounded by contract: a fixed number of queries per cycle, a fixed page cap per
query, a fixed write limit, and no retry storm — the API is open and needs no
credentials, so an outage degrades to a warning, never to a stalled timer.

Deliberately out of scope: English translation of the speeches (the AI26
Eduskunta path translates, but collection-first means text as published; the
records keep ``translation_status: pending`` so a later stage can fill it) and
any change to the sampling frame beyond the codebook's own terms.
"""

from __future__ import annotations

import argparse
import json
import time
from collections.abc import Callable, Iterable, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import yaml

from .collectors.eduskunta import _request, scan_speeches
from .config import Settings
from .distributed_capture import DistributedCaptureSink
from .realtime import parse_source_time

DEFAULT_PER_CYCLE_QUERIES = 3
DEFAULT_MAX_PAGES = 3
DEFAULT_WRITE_LIMIT = 60
CYCLE_SECONDS = 6 * 3600


def codebook_queries(path: Path, language: str = "fi") -> list[str]:
    """Read the collection codebook's discovery terms for one language.

    The codebook is collection-only sampling metadata (no analytical labels), so
    its terms are exactly the right query register for a keyword-selected
    parliamentary sample.
    """
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    terms = ((data.get("discovery_terms") or {}).get(language)) or []
    queries = [str(term).strip() for term in terms if str(term).strip()]
    if not queries:
        raise ValueError(f"no discovery terms for language {language!r} in {path}")
    return queries


def select_queries(queries: Sequence[str], *, per_cycle: int, slot: int) -> list[str]:
    """Deterministic rotation: consecutive slots cover every term before repeating.

    Stateless on purpose — the timer slot is derived from the clock, so a missed
    or restarted cycle cannot leave one term permanently unqueried.
    """
    if not queries:
        return []
    per_cycle = max(1, min(per_cycle, len(queries)))
    start = (slot * per_cycle) % len(queries)
    return [queries[(start + index) % len(queries)] for index in range(per_cycle)]


def cycle_slot(now: datetime, *, seconds: int = CYCLE_SECONDS) -> int:
    return int(now.timestamp()) // max(1, seconds)


def window_start(study_config: Path) -> datetime | None:
    data = yaml.safe_load(study_config.read_text(encoding="utf-8")) or {}
    start = (data.get("window") or {}).get("start")
    if not start:
        return None
    parsed = start if isinstance(start, datetime) else datetime.fromisoformat(str(start))
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed


def run_cycle(
    *,
    settings: Settings,
    sink: DistributedCaptureSink,
    queries: Sequence[str],
    collection_id: str,
    max_pages: int,
    write_limit: int,
    floor: datetime | None = None,
    fetch: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Scan the selected queries, write unseen speeches, return a measured summary."""
    summary: dict[str, Any] = {
        "status": "ok",
        "project_id": settings.project_id,
        "collection_id": collection_id,
        "queries": list(queries),
        "queries_scanned": 0,
        "records_scanned": 0,
        "records_rejected": 0,
        "records_entered": 0,
        "page_cap_reached": False,
        "records_written": 0,
        "records_new": 0,
        "skipped_existing": 0,
        "skipped_before_window": 0,
        "warnings": [],
        "errors": [],
    }
    owned_client = None
    if fetch is None:
        owned_client = httpx.Client(timeout=30, follow_redirects=False, trust_env=False)
        fetch = lambda payload: _request(owned_client, payload)  # noqa: E731
    try:
        for query in queries:
            if summary["records_written"] >= write_limit:
                break
            try:
                result = scan_speeches(fetch, query=query, max_pages=max_pages)
            except (httpx.HTTPError, ValueError) as exc:
                summary["errors"].append(f"{query}: {type(exc).__name__}: {str(exc)[:120]}")
                continue
            summary["queries_scanned"] += 1
            summary["records_scanned"] += len(result.records)
            summary["records_rejected"] += max(0, result.raw_items_seen - len(result.records))
            summary["page_cap_reached"] |= any("page cap reached" in w for w in result.warnings)
            summary["warnings"].extend(result.warnings)
            for record in result.records:
                if summary["records_written"] >= write_limit:
                    break
                published = parse_source_time(record.source.created_at)
                if floor is not None and published is not None and published < floor:
                    summary["skipped_before_window"] += 1
                    continue
                if sink.records.contains(record.source_url, collection_id=collection_id):
                    summary["skipped_existing"] += 1
                    continue
                if record.provenance:
                    provenance = record.provenance[-1]
                    provenance.metadata["caller"] = settings.caller
                    provenance.metadata["execution"] = settings.execution
                    if settings.run_id and not provenance.run_id:
                        provenance.run_id = settings.run_id
                payload = record.model_dump(mode="json")
                payload["collection_id"] = collection_id
                payload["arena"] = "parliamentary"
                try:
                    _, created = sink.ingest_with_status(payload)
                except Exception as exc:  # noqa: BLE001 - one bad record must not stop the cycle
                    summary["errors"].append(f"{record.source_url}: {str(exc)[:160]}")
                    continue
                summary["records_written"] += 1
                summary["records_new"] += int(bool(created))
                summary["records_entered"] += int(bool(created))
            sleep(0.1)
    finally:
        if owned_client is not None:
            owned_client.close()
    if summary["errors"]:
        summary["status"] = "partial"
    # A capped search is the normal shape of this collector: the wrapper runs with
    # `--max-pages 3`, so `page_cap_reached` is true on almost every cycle even when the
    # cycle behaved perfectly. Using "cap reached and nothing written" as the failure
    # signal made the unit fail every six hours for a benign steady state — measured on
    # NooPunk, run fi27-eduskunta-20261208T175016Z: 96 records scanned, 83 outside the
    # study window, 13 already stored, 0 written, status `degraded`, exit 1. A unit that
    # is red for a reason nobody can act on hides the failures somebody can.
    #
    # What still means failure: a cycle that retrieved no usable record at all, and a
    # cycle that retrieved records but could neither write, recognise nor place any of
    # them. Coverage warnings stay in `warnings` as evidence either way; they no longer
    # decide the exit code on their own.
    # A transport error is `partial` and stays `partial`: "the API did not answer" and
    # "the API answered with nothing usable" are different failures and only one of them
    # is worth retrying immediately.
    if summary["errors"]:
        pass
    elif summary["records_scanned"] == 0:
        summary["status"] = "degraded"
        summary["warnings"].append(
            "eduskunta retrieved no usable record: coverage unverified"
        )
    elif (
        summary["records_written"] == 0
        and summary["skipped_existing"] == 0
        and summary["skipped_before_window"] == 0
    ):
        summary["status"] = "degraded"
        summary["warnings"].append(
            "eduskunta zero writes and no record accounted for"
        )
    return summary


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="laclaugpt-fi27-eduskunta")
    parser.add_argument("--study-config", required=True)
    parser.add_argument("--codebook", required=True)
    parser.add_argument("--collection-id", default="fi27")
    parser.add_argument("--per-cycle-queries", type=int, default=DEFAULT_PER_CYCLE_QUERIES)
    parser.add_argument("--max-pages", type=int, default=DEFAULT_MAX_PAGES)
    parser.add_argument("--write-limit", type=int, default=DEFAULT_WRITE_LIMIT)
    parser.add_argument("--floor", default=None,
                        help=("publication-date floor (YYYY-MM-DD). Default: the study "
                              "window start. An earlier floor is a sampling/backfill "
                              "decision, so it is always explicit on the command line."))
    parser.add_argument("--query", action="append", default=None,
                        help="override the codebook terms (repeatable); bypasses rotation")
    parser.add_argument("--slot", type=int, default=None,
                        help="rotation slot override for a deterministic replay")
    args = parser.parse_args(list(argv) if argv is not None else None)

    study_config = Path(args.study_config)
    if args.query:
        queries = [str(q).strip() for q in args.query if str(q).strip()]
    else:
        slot = args.slot if args.slot is not None else cycle_slot(datetime.now(timezone.utc))
        queries = select_queries(
            codebook_queries(Path(args.codebook)),
            per_cycle=args.per_cycle_queries,
            slot=slot,
        )
    settings = Settings()
    sink = DistributedCaptureSink(settings)
    if args.floor:
        floor = datetime.fromisoformat(args.floor).replace(tzinfo=timezone.utc)
    else:
        floor = window_start(study_config)
    summary = run_cycle(
        settings=settings,
        sink=sink,
        queries=queries,
        collection_id=args.collection_id,
        max_pages=args.max_pages,
        write_limit=args.write_limit,
        floor=floor,
    )
    summary["run_id"] = settings.run_id
    print(json.dumps(summary, ensure_ascii=False, indent=2, default=str))
    return 0 if summary["status"] == "ok" else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
