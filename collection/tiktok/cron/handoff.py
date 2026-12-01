#!/usr/bin/env python3
"""Collection → Analysis handoff, every minute, bounded and idempotent (#581).

    flock -n /tmp/tiktok-handoff.lock python -m collection.tiktok.cron.handoff

Copy first, flag second (see ``handoff.copy_to_analysis``): a crash between the two is a re-run, not a
lost record. The analysis collection is in the same database.
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime

from .. import database, handoff
from ..config import load
from ..ingest import open_database


def run(limit: int = 25, config: str | None = None) -> dict[str, object]:
    settings = load(config) if config else load()
    collection = open_database(settings)
    analysis = collection.database[database.ANALYSIS_COLLECTION]
    counts = handoff.copy_to_analysis(collection, analysis, limit=limit)
    return {"ran_at": datetime.now(tz=UTC).isoformat(), **counts}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=25)
    parser.add_argument("--config")
    args = parser.parse_args(argv)
    print(
        json.dumps(run(limit=max(1, args.limit), config=args.config), indent=2, ensure_ascii=False)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
