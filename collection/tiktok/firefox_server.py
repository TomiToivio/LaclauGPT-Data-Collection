"""Loopback Firefox capture bridge for the isolated NooPunk pilot."""

import argparse
import hmac
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse

from .config import Settings, load
from .ingest import ingest, open_database


def allowed_tab(url: str, settings: Settings) -> bool:
    from urllib.parse import parse_qs, unquote

    parts = urlparse(url)
    if parts.scheme != "https" or parts.hostname != "www.tiktok.com":
        return False
    path = unquote(parts.path).rstrip("/")
    if path.startswith("/@"):
        return path.split("/")[1][1:] in settings.accounts
    if path.startswith("/tag/"):
        return path.split("/")[-1] in settings.hashtags
    return path == "/search" and parse_qs(parts.query).get("q", [""])[0] in settings.searches


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    args = parser.parse_args()
    settings = load(args.config)
    token = os.environ.get("TIKTOK_CAPTURE_TOKEN", "")
    if len(token) < 32:
        raise SystemExit("Capture token must be at least 32 characters")
    collection = open_database(settings)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: object) -> None:
            pass

        def do_POST(self) -> None:
            if self.path != "/capture" or not hmac.compare_digest(
                self.headers.get("Authorization", ""), "Bearer " + token
            ):
                self.send_error(403)
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 8 * 1024 * 1024:
                    self.send_error(413)
                    return
                payload = json.loads(self.rfile.read(size))
                if not allowed_tab(payload["tab"], settings):
                    self.send_error(403)
                    return
                ingest(
                    payload["body"],
                    settings=settings,
                    collection=collection,
                    surface=payload["tab"],
                    request_url=payload["url"],
                )
                self.send_response(204)
                self.end_headers()
            except Exception:
                self.send_error(400, "Capture failed")

    HTTPServer(("127.0.0.1", 8771), Handler).serve_forever()


if __name__ == "__main__":
    main()
