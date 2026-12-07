#!/usr/bin/env python3
"""Visit each verified target page in a running Marionette Firefox, one pass per run.

The capture add-on records whatever page the browser is on, so continuous capture
from N accounts needs the browser to actually visit N pages. `capture_browser_boot.py`
opens exactly one URL at boot; this is the companion that walks the rest.

It is deliberately dull: connect to the already-running browser, navigate, wait long
enough for the add-on to capture, go to the next target. No new scheduler, no second
browser, no separate capture path — it drives the same supervised session (issue #614).

Targets file: one URL per line. Blank lines and lines starting with `#` are ignored.
Keep it out of the public tree: it is an operational watchlist.

Usage:
    capture_browser_tour.py --port 2829 --targets ~/fi27/targets.txt --dwell 30
    capture_browser_tour.py --port 2829 --targets ~/fi27/targets.txt --dwell 30 --start-at 4
"""

from __future__ import annotations

import argparse
import json
import socket
import sys
import time
from pathlib import Path


def _recv(sock: socket.socket):
    buf = b""
    while not buf.endswith(b":"):
        chunk = sock.recv(1)
        if not chunk:
            raise ConnectionError("marionette closed")
        buf += chunk
    length = int(buf[:-1])
    data = b""
    while len(data) < length:
        data += sock.recv(length - len(data))
    return json.loads(data.decode("utf-8"))


def _call(sock: socket.socket, msg_id: int, name: str, params: dict | None = None):
    payload = json.dumps([0, msg_id, name, params or {}]).encode("utf-8")
    sock.sendall(str(len(payload)).encode("ascii") + b":" + payload)
    reply = _recv(sock)
    return reply[2], reply[3]


def connect(port: int, timeout: float) -> socket.socket:
    deadline = time.monotonic() + timeout
    last: Exception | None = None
    while time.monotonic() < deadline:
        try:
            sock = socket.create_connection(("127.0.0.1", port), timeout=10)
            _recv(sock)  # marionette handshake
            _call(sock, 0, "WebDriver:NewSession", {"capabilities": {}})
            return sock
        except OSError as exc:
            last = exc
            time.sleep(2)
    raise SystemExit(f"marionette on :{port} did not answer within {timeout}s: {last}")


def load_targets(path: Path) -> list[str]:
    targets = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if not line.startswith(("http://", "https://")):
            raise SystemExit(f"not a URL in {path}: {line!r}")
        targets.append(line)
    if not targets:
        raise SystemExit(f"no targets in {path}")
    return targets


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--targets", type=Path, required=True)
    parser.add_argument("--dwell", type=float, default=30.0, help="seconds per page")
    parser.add_argument("--start-at", type=int, default=0, help="index to begin at")
    parser.add_argument("--timeout", type=float, default=60.0)
    args = parser.parse_args(argv)

    targets = load_targets(args.targets)
    start = args.start_at % len(targets)
    ordered = targets[start:] + targets[:start]

    sock = connect(args.port, args.timeout)
    failures = 0
    try:
        _call(sock, 1, "Marionette:SetContext", {"value": "content"})
        for index, url in enumerate(ordered, start=1):
            err, _ = _call(sock, 100 + index, "WebDriver:Navigate", {"url": url})
            if err:
                # One unreachable page must not end the pass.
                failures += 1
                print(f"navigate failed: {url} ({err})", file=sys.stderr)
                continue
            print(f"visited {url}")
            time.sleep(args.dwell)
    finally:
        sock.close()

    print(f"tour done: {len(ordered) - failures}/{len(ordered)} visited from index {start}")
    return 1 if failures == len(ordered) else 0


if __name__ == "__main__":
    raise SystemExit(main())
