#!/usr/bin/env python3
"""Install the capture add-on into a running Marionette Firefox and open the study page.

The collector add-on is unsigned, so on release Firefox it can only be loaded as a
temporary add-on. That is session-scoped: a browser restart loses it. This helper is
the boot half of the supervised launcher — point a systemd unit's ExecStartPost at it
and the session always comes back with the add-on installed and the study page open.

Usage:
    capture_browser_boot.py --port 2828 --xpi /path/collector.xpi \
        --url https://x.com/home [--timeout 60]
"""
from __future__ import annotations

import argparse
import json
import socket
import sys
import time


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
        except OSError as exc:  # browser still starting
            last = exc
            time.sleep(2)
    raise SystemExit(f"marionette on :{port} did not answer within {timeout}s: {last}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--xpi", required=True)
    parser.add_argument("--url", required=True)
    parser.add_argument("--addon-id", default="laclaugpt-collector@laclaugpt.org")
    parser.add_argument("--timeout", type=float, default=60.0)
    args = parser.parse_args(argv)

    sock = connect(args.port, args.timeout)
    try:
        _call(sock, 1, "Addon:Uninstall", {"id": args.addon_id})
        err, res = _call(sock, 2, "Addon:Install", {"path": args.xpi, "temporary": True})
        if err:
            print(f"addon install failed: {err}", file=sys.stderr)
            return 1
        installed = res.get("value") if isinstance(res, dict) else res
        if installed != args.addon_id:
            print(f"unexpected addon id: {installed}", file=sys.stderr)
            return 1
        _call(sock, 3, "Marionette:SetContext", {"value": "content"})
        err, _ = _call(sock, 4, "WebDriver:Navigate", {"url": args.url})
        if err:
            print(f"navigation failed: {err}", file=sys.stderr)
            return 1
        print(f"addon {args.addon_id} installed; opened {args.url}")
        return 0
    finally:
        sock.close()


if __name__ == "__main__":
    raise SystemExit(main())