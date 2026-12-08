#!/usr/bin/env python3
"""Attach the capture add-on to a running Marionette Firefox without disturbing its tabs.

Two rules, learned the hard way (TikTok throttles clients that keep opening fresh
windows and tabs):

* install the add-on only when it is missing — never uninstall/reinstall a live one;
* reuse the tab that already shows the study site, and navigate only that tab, never a
  new window or a new tab.

The add-on is unsigned, so on release Firefox it can only be loaded as a temporary
add-on, which is why a session needs this helper at all. Point a systemd unit's
ExecStartPost at it; combined with session restore (browser.startup.page=3) the same
window and tab come back after a restart.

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
from urllib.parse import urlparse

ADDON_CHECK_JS = """
const done = arguments[arguments.length - 1];
const id = arguments[0];
(async () => {
  try {
    const {AddonManager} = ChromeUtils.importESModule("resource://gre/modules/AddonManager.sys.mjs");
    const addon = await AddonManager.getAddonByID(id);
    done({installed: !!addon, version: addon ? addon.version : null});
  } catch (e) {
    done({error: String(e)});
  }
})();
"""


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


def _host_of(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower()
    except ValueError:
        return ""


def _same_site(url: str, target: str) -> bool:
    have, want = _host_of(url), _host_of(target)
    if not have or not want:
        return False
    return have == want or have.endswith("." + want) or want.endswith("." + have)


def ensure_addon(sock, addon_id: str, xpi: str) -> str:
    """Install the additive only when absent. A live add-on is left untouched."""
    _call(sock, 10, "Marionette:SetContext", {"value": "chrome"})
    err, res = _call(
        sock, 11, "WebDriver:ExecuteAsyncScript",
        {"script": ADDON_CHECK_JS, "args": [addon_id], "scriptTimeout": 15000},
    )
    state = (res or {}).get("value", {}) if not err else {}
    if state.get("installed"):
        return f"already installed {state.get('version') or ''}".strip()
    err, res = _call(sock, 12, "Addon:Install", {"path": xpi, "temporary": True})
    if err:
        raise SystemExit(f"addon install failed: {err}")
    installed = res.get("value") if isinstance(res, dict) else res
    if installed != addon_id:
        raise SystemExit(f"unexpected addon id: {installed}")
    return "installed now"


def open_without_new_tab(sock, target: str, addon_id: str, xpi: str) -> str:
    state = ensure_addon(sock, addon_id, xpi)
    _call(sock, 20, "Marionette:SetContext", {"value": "content"})

    _err, handles = _call(sock, 21, "WebDriver:GetWindowHandles", {})
    handles = handles if isinstance(handles, list) else []
    if not handles:  # no tab at all — Firefox will have given us one
        err, _ = _call(sock, 22, "WebDriver:Navigate", {"url": target})
        if err:
            raise SystemExit(f"navigation failed: {err}")
        return f"{state}; opened the only tab"

    for idx, handle in enumerate(handles):
        _call(sock, 30 + idx, "WebDriver:SwitchToWindow", {"handle": handle, "focus": False})
        _err, raw = _call(sock, 40 + idx, "WebDriver:GetCurrentURL", {})
        current = raw.get("value", "") if isinstance(raw, dict) else (raw or "")
        if _same_site(current, target):
            _call(sock, 60, "WebDriver:SwitchToWindow", {"handle": handle, "focus": False})
            return f"{state}; reused the existing tab {current}"

    # Nothing shows the study site: navigate the tab we are already on, never a new one.
    _call(sock, 70, "WebDriver:SwitchToWindow", {"handle": handles[0], "focus": False})
    err, _ = _call(sock, 71, "WebDriver:Navigate", {"url": target})
    if err:
        raise SystemExit(f"navigation failed: {err}")
    return f"{state}; navigated the existing tab to {target}"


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
        outcome = open_without_new_tab(sock, args.url, args.addon_id, args.xpi)
        print(f"addon {args.addon_id}: {outcome}")
        return 0
    finally:
        sock.close()


if __name__ == "__main__":
    raise SystemExit(main())