"""Fetch the configured TikTok accounts with yt-dlp and store them through the collector.

Why this exists: the pilot normally receives pages from a Firefox capture bridge, which
needs a browser, a loaded add-on and a logged-in tab. For collecting test data that is
too much machinery. This module asks yt-dlp for the account's video list and feeds the
result into the same ``store`` step the browser path uses, so there is one download and
archive path, not two.

What this does not do: search and hashtag surfaces. yt-dlp implements account and single
video extraction for TikTok, not keyword search, so those settings are reported as
skipped rather than silently ignored.

Usage:

    python -m collection.tiktok.fetch --config data/config/tiktok-v2.toml
    python -m collection.tiktok.fetch --config ... --account distilled_ai --limit 5
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone

from .config import Settings, load
from .ingest import open_database, store
from .schema import build

#: Run yt-dlp through *this* interpreter, not through PATH. A collector started from cron, a service unit or an
#: editor task has a different PATH than the shell it was installed from, and then "yt-dlp is installed" is true for
#: `python -m yt_dlp` and false for the name — which is exactly how the first localhost run failed.
YTDLP = (sys.executable, "-m", "yt_dlp")


def entries_for(account: str, limit: int) -> list[dict]:
    """The account's most recent videos, as yt-dlp describes them. No browser involved."""
    result = subprocess.run(
        [
            *YTDLP,
            "--flat-playlist",
            "--playlist-end",
            str(limit),
            "--dump-single-json",
            "--no-warnings",
            "https://www.tiktok.com/@" + account,
        ],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip().splitlines()[-1] if result.stderr.strip() else "yt-dlp failed")
    playlist = json.loads(result.stdout)
    return playlist.get("entries") or []


def media_url_for(video_url: str) -> str | None:
    """The direct media URL for one video, or None when yt-dlp cannot resolve it.

    The collector's downloader fetches ``source_file``; handing it the page URL would
    store HTML and call it media, so the stream URL has to be resolved first.
    """
    result = subprocess.run(
        [*YTDLP, "-f", "b", "--get-url", "--no-warnings", video_url],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    url = (result.stdout or "").strip().splitlines()
    return url[0] if result.returncode == 0 and url else None


class YtDlpFetcher:
    """Download media through yt-dlp, which is the only client TikTok's CDN accepts.

    The collector hands a fetcher the stored media URL, but that signed CDN URL answers
    403 to a plain HTTP request. yt-dlp already knows how to turn the video page into a
    stream, so this fetcher maps the CDN URL back to its page and lets yt-dlp do the work.
    """

    def __init__(self, pages: dict[str, str]) -> None:
        self.pages = pages

    def fetch(self, url: str) -> bytes:
        from .download import DownloadError

        page = self.pages.get(url, url)
        result = subprocess.run(
            [*YTDLP, "-f", "b", "--no-warnings", "-o", "-", page],
            capture_output=True,
            timeout=300,
            check=False,
        )
        if result.returncode != 0 or not result.stdout:
            detail = (result.stderr or b"").decode("utf-8", "replace").strip().splitlines()
            raise DownloadError("yt-dlp: " + (detail[-1] if detail else "no output"))
        return result.stdout


def record_from_entry(entry: dict, settings: Settings, media_url: str | None = None) -> dict:
    """Map one yt-dlp entry onto the sixteen-field contract.

    yt-dlp gives us the caption, the account, the publication time and the counts; the
    rest of its metadata goes into ``source_json`` where platform detail belongs.
    """
    published = entry.get("timestamp")
    return build(
        source_url=entry["url"],
        source_id=str(entry["id"]),
        source_text=entry.get("description") or None,
        source_type="tiktok",
        source_title=entry.get("title") or None,
        source_author=entry.get("uploader") or entry.get("channel") or None,
        source_published=(
            datetime.fromtimestamp(published, tz=timezone.utc).isoformat() if published else None
        ),
        source_json={
            "platform": "tiktok",
            "discovery": {"surface": "account", "account": entry.get("uploader")},
            "metrics": {
                "view_count": entry.get("view_count"),
                "like_count": entry.get("like_count"),
                "comment_count": entry.get("comment_count"),
                "repost_count": entry.get("repost_count"),
            },
            "duration": entry.get("duration"),
        },
        source_file=media_url,
        source_project=[settings.project],
        source_reason=settings.reason,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--account", action="append", default=[], help="only these accounts")
    parser.add_argument("--limit", type=int, default=0, help="videos per account (default: max_videos)")
    args = parser.parse_args(argv)

    settings = load(args.config)
    collection = open_database(settings)
    accounts = args.account or list(settings.accounts)
    per_account = args.limit or settings.max_videos

    totals = {"inserted": 0, "updated": 0, "archived": 0, "failed": 0, "skipped_media": 0}
    for account in accounts:
        try:
            entries = entries_for(account, per_account)
        except Exception as error:  # noqa: BLE001 - one broken surface must not stop the run
            print(f"@{account}\n  fetch failed: {error}")
            continue

        records = []
        pages: dict[str, str] = {}
        for entry in entries:
            media_url = media_url_for(entry["url"]) if settings.download else None
            if media_url:
                pages[media_url] = entry["url"]
            elif settings.download:
                print(f"  no media url for {entry['url']}")
            records.append(record_from_entry(entry, settings, media_url))
        summary = store(
            records,
            settings=settings,
            collection=collection,
            fetcher=YtDlpFetcher(pages) if settings.download else None,
        )
        for key in totals:
            totals[key] += summary.get(key, 0)
        print(f"@{account}\n  found {len(entries)}, " + ", ".join(
            f"{key} {summary.get(key, 0)}" for key in ("inserted", "updated", "archived", "failed")
        ))
        for url, reason in summary.get("errors", {}).items():
            print(f"  media failed {url}: {reason}")

    if settings.searches or settings.hashtags:
        print("\nskipped surfaces (yt-dlp has no TikTok search/hashtag extraction):")
        for term in settings.searches:
            print("  search " + term)
        for tag in settings.hashtags:
            print("  hashtag " + tag)

    print("\ntotal:", ", ".join(f"{key} {value}" for key, value in totals.items()))
    print("in database:", collection.count_documents({}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
