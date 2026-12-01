"""NooPunk-only isolated TikTok pilot; uses the existing capture parser."""
import argparse
import hmac
import json
import os
import socket
import tomllib
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlparse

from database import COLLECTION, handoff, save, setup
from schema import source_record

from laclaugpt_data_collection.collectors.platforms.tiktok import capture, map_item


def convert(post: dict, settings: dict) -> dict | None:
    item = map_item(post)
    native = item["id"]
    file_url = item["video_url"]
    if not native or not file_url or post.get("imagePost"):
        return None
    # Stable ID URL even when an account changes its handle.
    url = f"https://www.tiktok.com/video/{native}"
    fields = ("likes", "comments", "shares", "plays", "hashtags", "challenges",
              "music_name", "music_author", "author_full", "stickers")
    metadata = {k: item[k] for k in fields}
    metadata["dataset"] = settings["collection"]["dataset"]
    return source_record(
        url, "tiktok", settings["collection"]["reason"], settings["collection"]["projects"],
        native_id=native, source_text=item["body"], source_author=item["author"] or None,
        source_published=item["timestamp"] or None, source_json=metadata,
        source_file=file_url, source_downloaded=False,
    )


def allowed_tab(url: str, settings: dict) -> bool:
    from urllib.parse import parse_qs, unquote
    parts = urlparse(url)
    if parts.scheme != "https" or parts.hostname != "www.tiktok.com":
        return False
    path = unquote(parts.path).rstrip("/")
    tiktok = settings["tiktok"]
    if path.startswith("/@"):
        return path.split("/")[1][1:] in tiktok["accounts"]
    if path.startswith("/tag/"):
        return path.split("/")[-1] in tiktok["hashtags"]
    return path == "/search" and parse_qs(parts.query).get("q", [""])[0] in tiktok["searches"]


def main() -> None:
    from pymongo import MongoClient
    from redis import Redis
    from download import archive

    if socket.gethostname().split(".")[0].lower() != "noopunk":
        raise SystemExit("Live pilot is restricted to NooPunk")
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["capture", "recover", "handoff"])
    parser.add_argument("--config", required=True, type=Path)
    args = parser.parse_args()
    settings = tomllib.loads(args.config.read_text())
    if not settings["collection"]["enabled"]:
        raise SystemExit("Pilot disabled")
    uri = os.environ["MONGODB_URI"]
    if urlparse(uri).hostname not in ("localhost", "127.0.0.1"):
        raise SystemExit("Use the new local MongoDB instance")
    redis_url = os.environ["REDIS_URL"]
    if urlparse(redis_url).hostname not in ("localhost", "127.0.0.1"):
        raise SystemExit("Use local Redis")
    Redis.from_url(redis_url).ping()
    db = MongoClient(uri, serverSelectionTimeoutMS=5000)[settings["database"]["name"]]
    db.command("ping")
    setup(db)
    if args.command == "handoff":
        print("Transferred", handoff(db))
        return
    if args.command == "recover":
        for row in db[COLLECTION].find({"source_type": "tiktok",
                                        "source_downloaded": False}).limit(50):
            archive(db, row["source_url"], settings)
        return

    token = os.environ["TIKTOK_CAPTURE_TOKEN"]
    if len(token) < 32:
        raise SystemExit("Capture token must be at least 32 characters")
    pool = ThreadPoolExecutor(max_workers=settings["media"]["parallel_downloads"])

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: object) -> None:
            pass

        def do_POST(self) -> None:
            if self.path != "/capture" or not hmac.compare_digest(
                    self.headers.get("Authorization", ""), "Bearer " + token):
                self.send_error(403)
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 8 * 1024 * 1024:
                    self.send_error(413)
                    return
                payload = json.loads(self.rfile.read(size))
                tab = payload["tab"]
                if not allowed_tab(tab, settings):
                    self.send_error(403)
                    return
                for post in capture(payload["body"], tab, payload["url"]):
                    record = convert(post, settings)
                    if record is None:
                        continue
                    if (not db[COLLECTION].find_one({"source_url": record["source_url"]})
                            and db[COLLECTION].count_documents({}) >= settings["collection"]["max_videos"]):
                        continue
                    if save(db, record):
                        pool.submit(archive, db, record["source_url"], settings)
                self.send_response(204)
                self.end_headers()
            except Exception:
                self.send_error(400, "Capture failed")

    HTTPServer(("127.0.0.1", 8771), Handler).serve_forever()


if __name__ == "__main__":
    main()
