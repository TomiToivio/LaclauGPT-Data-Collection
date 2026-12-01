#!/usr/bin/env python3
"""Recovery job: archive media for records whose signed URL had already expired (#581).

This is not the normal path — the capture event triggers the download within seconds, because a
TikTok ``downloadAddr`` dies quickly. This job exists for the cases that actually happen: the laptop
was asleep, the upload failed, the process was killed. It is idempotent, bounded, and it does not use
Redis: one flock, one collection, one loop.

    flock -n /tmp/tiktok-media.lock python -m collection.tiktok.cron.media_recovery

Cron every minute, ``--limit`` bounded so a backlog cannot starve the machine.
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime

from .. import database, download
from ..config import load
from ..ingest import open_database
from ..schema import utc_now


def run(limit: int = 10, config: str | None = None) -> dict[str, object]:
    settings = load(config) if config else load()
    if not settings.enabled or not settings.download or not settings.upload_to_allas:
        return {"archived": 0, "failed": 0, "errors": {}, "skipped": "media recovery disabled"}
    collection = open_database(settings)
    fetcher = download.HttpFetcher()
    uploader = download.AllasUploader()

    archived = failed = 0
    errors: dict[str, str] = {}
    for record in database.pending_media(collection, limit=limit):
        result = download.download_and_archive(
            source_url=record["source_url"],
            source_id=str(record.get("source_id") or ""),
            source_type="tiktok",
            media_url=record["source_file"],
            fetcher=fetcher,
            uploader=uploader,
            staging_dir=settings.staging_dir,
        )
        if result.error:
            failed += 1
            errors[record["source_url"]] = result.error
            collection.update_one(
                {"source_url": record["source_url"]},
                {
                    "$set": {
                        "source_json.media.last_error": result.error,
                        "source_update": utc_now(),
                    }
                },
            )
            continue
        database.mark_downloaded(
            collection, record["source_url"], allas_uri=result.allas_uri, now=utc_now()
        )
        archived += 1

    return {
        "ran_at": datetime.now(tz=UTC).isoformat(),
        "archived": archived,
        "failed": failed,
        "errors": errors,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--config")
    args = parser.parse_args(argv)
    print(
        json.dumps(run(limit=max(1, args.limit), config=args.config), indent=2, ensure_ascii=False)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
