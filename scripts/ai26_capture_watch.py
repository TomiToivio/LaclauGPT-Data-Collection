#!/usr/bin/env python3
"""Collect captures the browser dropped into its Downloads folder (#494).

The Firefox add-on posts to the local backend. When the browser is on Windows and the backend is a
WSL2 guest, that post crosses a loopback boundary that is not always there — and the failure is
silent: the add-on sees a dead port and the study sees an empty day. The add-on therefore also writes
the payload as a file into `Downloads/ai26-captures/`, which both sides can see, and this watcher
delivers those files to the same `/capture` endpoint the add-on would have used.

One file is one capture. Successful deliveries move to `processed/`, temporary errors to
`failed/` for automatic retries, and malformed captures to `invalid/`.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_BACKEND = "http://127.0.0.1:8765"


def deliver(path: Path, backend: str, timeout: float = 20.0) -> tuple[bool, str]:
    """POST one dropped file to the backend, exactly as the add-on would have."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return False, f"unreadable: {exc}"
    if not isinstance(payload, dict) or not payload.get("platform"):
        return False, "not a capture payload"
    request = urllib.request.Request(
        f"{backend.rstrip('/')}/capture",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - loopback
            body = response.read().decode("utf-8", errors="replace")
        return response.status == 200, body[:200]
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}"
    except Exception as exc:  # noqa: BLE001 - the watcher must survive a flapping backend
        return False, str(exc)[:200]


def sweep(inbox: Path, backend: str, keep: bool = False, retry_delay: float = 30.0) -> dict[str, int]:
    """Deliver fresh captures and retry transient failures after a cooldown."""
    counts = {"delivered": 0, "failed": 0, "ignored": 0}
    failed_dir = inbox / "failed"
    candidates = [(path, False) for path in sorted(inbox.glob("*.json"))]
    if failed_dir.is_dir():
        candidates.extend((path, True) for path in sorted(failed_dir.glob("*.json")))
    for path, is_retry in candidates:
        if path.name.startswith("."):
            counts["ignored"] += 1
            continue
        if is_retry and time.time() - path.stat().st_mtime < retry_delay:
            continue
        ok, detail = deliver(path, backend)
        invalid = detail.startswith(("unreadable:", "not a capture payload"))
        folder = inbox / ("processed" if ok else "invalid" if invalid else "failed")
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / path.name
        try:
            if target == path:
                os.utime(path, None)
            elif keep and not is_retry:
                shutil.copy2(path, target)
                if ok:
                    path.unlink()
            else:
                shutil.move(str(path), str(target))
        except OSError:
            counts["failed"] += 1
            continue
        counts["delivered" if ok else "failed"] += 1
        print(f"{'ok  ' if ok else 'fail'} {path.name} {detail}", flush=True)
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--inbox", type=Path, required=True, help="operator-configured capture download directory")
    parser.add_argument("--backend", default=DEFAULT_BACKEND)
    parser.add_argument("--interval", type=float, default=5.0, help="seconds between sweeps; 0 = once")
    parser.add_argument("--keep", action="store_true", help="copy instead of moving (debugging)")
    args = parser.parse_args(argv)

    args.inbox.mkdir(parents=True, exist_ok=True)
    if args.interval <= 0:
        counts = sweep(args.inbox, args.backend, keep=args.keep)
        print(json.dumps(counts))
        return 0 if counts["failed"] == 0 else 1
    print(f"watching {args.inbox} -> {args.backend}", flush=True)
    try:
        while True:
            sweep(args.inbox, args.backend, keep=args.keep)
            time.sleep(args.interval)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
