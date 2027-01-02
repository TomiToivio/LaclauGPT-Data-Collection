#!/usr/bin/env python3
"""Ingest one captured TikTok payload into the frozen schema and archive its media (#581).

This is the entry point the capture side calls per page/API response, and the one an operator can run
by hand against a saved payload file:

    python -m collection.tiktok.ingest --capture page.html --surface https://www.tiktok.com/@distilled_ai

It writes records, starts the download immediately, and records the verified Allas reference. It
never claims a media archive it did not verify: a failed download leaves ``source_downloaded=false``
with the reason in ``source_json.media``.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from . import database, diagnosis, download, scraper
from .config import Settings, load
from .schema import utc_now


def open_database(settings: Settings, *, uri: str | None = None) -> Any:
    """A client for the configured database. Credentials come from the environment only.

    Configuration is validated **before** any driver is imported. A host that is not allowed to run
    the pilot, or a machine with no connection string, is a configuration mistake and should say so;
    importing pymongo first turned that into ``ModuleNotFoundError`` on any deployment that had not
    installed the distributed extras, which is a worse message for the same problem.
    """
    # The live pilot belongs to NooPunk (#581). Any other host may run it only when the
    # operator names that exact host, so a local test run is a recorded decision rather
    # than a boolean that quietly disables the rule everywhere.
    host = socket.gethostname().split(".")[0].lower()
    if host != "noopunk" and os.environ.get("LACLAUGPT_TIKTOK_ALLOW_HOST", "").lower() != host:
        raise SystemExit("Live pilot is restricted to NooPunk")
    if not settings.enabled:
        raise SystemExit("Pilot disabled")

    resolved = uri or os.environ.get("LACLAUGPT_MONGODB_URI", "")
    if not resolved:
        raise SystemExit(
            "LACLAUGPT_MONGODB_URI is not set; it belongs in the ignored environment file"
        )
    redis_url = os.environ.get("REDIS_URL", "")
    if any(
        urlparse(url).hostname not in ("localhost", "127.0.0.1") for url in (resolved, redis_url)
    ):
        raise SystemExit("Use local MongoDB and Redis")

    # Only now do we need the drivers: every check above is a configuration check.
    from pymongo import MongoClient
    from redis import Redis

    Redis.from_url(redis_url).ping()
    client = MongoClient(resolved, serverSelectionTimeoutMS=5000)
    client.admin.command("ping")
    collection = client[settings.database][settings.collection]
    database.ensure_indexes(collection)
    return collection


def _uploader_for(settings: Settings, supplied: download.Uploader | None) -> download.Uploader:
    """Resolve the archive writer without inventing a destination.

    A parse-only run, or a run with ``upload_to_allas = false``, must not construct the real
    ``AllasUploader``: that would make a missing bucket fail records that have no media to archive.
    When upload is disabled the refusing uploader is deliberate: media stays pending and says why.
    """
    if supplied is not None:
        return supplied
    if not settings.download:
        return _RefusingUploader("download disabled in settings: media stays pending")
    if not settings.upload_to_allas:
        return _RefusingUploader(
            "upload disabled: upload_to_allas = false, so media stays staged locally and pending"
        )
    return download.AllasUploader()


def ingest(
    payload: Any,
    *,
    settings: Settings,
    collection: Any,
    surface: str,
    request_url: str | None = None,
    fetcher: download.Fetcher | None = None,
    uploader: download.Uploader | None = None,
) -> dict[str, Any]:
    """Parse, upsert, and immediately archive. Returns a summary, including every failure."""
    records = scraper.records_from_capture(
        payload,
        surface_url=surface,
        project=settings.project,
        reason=settings.reason,
        captured_at=datetime.now(tz=UTC).isoformat(),
        limit=settings.max_videos,
        request_url=request_url,
    )
    # A capture that yields nothing has a cause, and it is not always "the account has no videos". Naming it here
    # means a pilot run says `session_required` instead of `parsed: 0` and sending someone to look for a bug.
    reason = diagnosis.diagnose(payload, parsed=len(records))
    fetcher = fetcher or download.HttpFetcher()
    uploader = _uploader_for(settings, uploader)
    summary = store(
        records, settings=settings, collection=collection, fetcher=fetcher, uploader=uploader
    )
    # The diagnosis is about the payload, which only this function has; storage reports what it stored.
    summary["reason"] = reason
    summary["video_count"] = diagnosis.video_count(payload)
    return summary


def store(
    records: list[dict[str, Any]],
    *,
    settings: Settings,
    collection: Any,
    fetcher: download.Fetcher | None = None,
    uploader: download.Uploader | None = None,
) -> dict[str, Any]:
    """Upsert the records, then download and archive each one that still needs media.

    Split out of ``ingest`` so a different front end (an HTTP fetch, a re-import) can
    feed the same storage step instead of growing a second download path.
    """

    inserted = updated = archived = failed = skipped_media = 0
    reasons: dict[str, str] = {}
    fetcher = fetcher or download.HttpFetcher()
    uploader = _uploader_for(settings, uploader)

    for record in records:
        identity = database.source_identity(record["source_url"])
        if (
            not collection.find_one({"source_url": {"$eq": identity}})
            and collection.count_documents({}) >= settings.max_videos
        ):
            continue
        action = database.upsert(collection, record)
        inserted += action == "inserted"
        updated += action == "updated"

        stored = collection.find_one(
            {"source_url": {"$eq": identity}},
            {"source_downloaded": 1, "source_allas": 1, "source_file": 1},
        )
        if not stored or not stored.get("source_file") or stored.get("source_downloaded"):
            continue
        if not settings.download:
            skipped_media += 1
            continue

        result = download.download_and_archive(
            source_url=record["source_url"],
            source_id=record["source_id"],
            source_type=record["source_type"],
            media_url=stored["source_file"],
            fetcher=fetcher,
            uploader=uploader,
            staging_dir=settings.staging_dir,
        )
        if result.error:
            failed += 1
            reasons[record["source_url"]] = result.error
            collection.update_one(
                {"source_url": {"$eq": identity}},
                {
                    "$set": {
                        "source_update": utc_now(),
                        "source_json.media.last_error": result.error,
                        "source_json.media.attempted_at": utc_now(),
                    }
                },
            )
            continue

        database.mark_downloaded(
            collection, record["source_url"], allas_uri=result.allas_uri, now=utc_now()
        )
        archived += 1

    return {
        "parsed": len(records),
        "inserted": inserted,
        "updated": updated,
        "archived": archived,
        "failed": failed,
        "skipped_media": skipped_media,
        "errors": reasons,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", required=True, type=Path, help="saved HTML or JSON payload")
    parser.add_argument("--surface", required=True, help="the URL the payload was captured from")
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--no-upload", action="store_true", help="parse and store, archive nothing")
    args = parser.parse_args(argv)

    settings = load(args.config) if args.config else load()
    payload = args.capture.read_text(encoding="utf-8", errors="replace")
    if payload.lstrip().startswith(("{", "[")):
        payload = json.loads(payload)

    collection = open_database(settings)
    result = ingest(
        payload,
        settings=settings,
        collection=collection,
        surface=args.surface,
        uploader=None if not args.no_upload else _RefusingUploader(),
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if not result["failed"] else 1


class _RefusingUploader:
    """Proves nothing was archived rather than silently skipping.

    Carries the *actual* reason: the first localhost run reported "disabled by --no-upload" when it was the
    settings file that had turned archiving off, which sends the reader to the wrong flag.
    """

    def __init__(self, reason: str = "upload disabled in settings") -> None:
        self.reason = reason

    def put(self, key: str, payload: bytes, *, content_type: str = "video/mp4") -> str:
        raise download.UploadError(self.reason)


if __name__ == "__main__":
    raise SystemExit(main())
