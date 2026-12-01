"""Immediate download and verified private Allas upload; cron uses the same path."""
import fcntl
import hashlib
import logging
import os
import subprocess
from pathlib import Path
from urllib.parse import urlparse

import httpx
from database import COLLECTION
from schema import now
from laclaugpt_data_collection.media import is_tiktok_media_host


def archive(db, url: str, settings: dict) -> None:
    root = Path("data/downloads/tiktok-v2")
    root.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(url.encode()).hexdigest()
    local = root / (key + ".mp4")
    with (root / (key + ".lock")).open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        row = db[COLLECTION].find_one({"source_url": url, "source_downloaded": False})
        if not row:
            return
        try:
            media = row["source_file"]
            if not local.exists():
                parts = urlparse(media)
                if (parts.scheme != "https" or parts.username or parts.password
                        or not is_tiktok_media_host(parts.hostname or "")):
                    raise ValueError("Unsupported media URL")
                partial = local.with_suffix(".part")
                with httpx.stream("GET", media, timeout=30, follow_redirects=False) as response:
                    response.raise_for_status()
                    if response.status_code != 200:
                        raise ValueError("Incomplete media")
                    size = 0
                    with partial.open("wb") as target:
                        for chunk in response.iter_bytes():
                            size += len(chunk)
                            if size > 256 * 1024 * 1024:
                                raise ValueError("Media exceeds pilot limit")
                            target.write(chunk)
                probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                                "-show_entries", "stream=codec_type", "-of", "csv=p=0",
                                str(partial)], check=True, capture_output=True, timeout=30)
                if b"video" not in probe.stdout:
                    raise ValueError("No video stream")
                partial.replace(local)
            with local.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            remote = os.environ["ALLAS_REMOTE"].rstrip("/") + "/" + key + ".mp4"
            subprocess.run(["rclone", "copyto", str(local), remote], check=True,
                           capture_output=True, timeout=300)
            verified = local.with_suffix(".verify")
            try:
                subprocess.run(["rclone", "copyto", remote, str(verified)], check=True,
                               capture_output=True, timeout=300)
                with verified.open("rb") as stream:
                    remote_digest = hashlib.file_digest(stream, "sha256").hexdigest()
                if remote_digest != digest:
                    raise ValueError("Allas verification failed")
            finally:
                verified.unlink(missing_ok=True)
            db[COLLECTION].update_one({"source_url": url}, {"$set": {
                "source_allas": remote, "source_downloaded": True, "source_update": now(),
                "source_json.sha256": digest, "source_json.byte_size": local.stat().st_size,
                "source_json.media_verified_at": now(),
            }, "$unset": {"source_json.media_error": ""}})
            local.unlink()
        except Exception as exc:
            logging.warning("Media archival failed: %s", type(exc).__name__)
            db[COLLECTION].update_one({"source_url": url}, {"$set": {
                "source_json.media_error": type(exc).__name__, "source_update": now(),
            }})
