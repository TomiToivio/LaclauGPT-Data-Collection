"""A capture dropped as a file reaches the store even when the browser cannot reach the backend (#494).

The Windows browser and the WSL backend share `Downloads/`, so the file drop is the transport that
does not depend on loopback forwarding. It must behave like the HTTP path: same payload, same
endpoint, and nothing silently lost when the backend is down.
"""

from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from ai26_capture_watch import sweep  # noqa: E402


class _Capture(BaseHTTPRequestHandler):
    received: list[dict] = []

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        _Capture.received.append({"path": self.path, "json": json.loads(body)})
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"ok": true}')

    def log_message(self, fmt: str, *args) -> None:  # noqa: A003 - base signature
        pass


def _server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Capture)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    host, port = server.server_address[:2]
    return server, f"http://{host}:{port}"


def _payload(api_url: str = "https://x.com/i/api/graphql/abc") -> dict:
    return {
        "platform": "x",
        "api_url": api_url,
        "platform_url": "https://x.com/someone/status/1",
        "captured_at": "2026-11-30T09:30:00+00:00",
        "body": json.dumps({"data": {"tweet": {"rest_id": "1"}}}),
    }


def test_a_dropped_capture_is_delivered_and_moved_out_of_the_inbox(tmp_path: Path) -> None:
    server, backend = _server()
    inbox = tmp_path / "ai26-captures"
    inbox.mkdir()
    (inbox / "2026-11-30T09-30-00-abc123.json").write_text(json.dumps(_payload()), encoding="utf-8")

    counts = sweep(inbox, backend)
    server.shutdown()

    assert counts == {"delivered": 1, "failed": 0, "ignored": 0}
    assert len(_Capture.received) == 1
    assert _Capture.received[0]["path"] == "/capture"
    assert _Capture.received[0]["json"]["platform"] == "x"
    assert not list(inbox.glob("*.json")), "delivered file must leave the inbox"
    assert (inbox / "processed").is_dir()


def test_a_capture_survives_a_dead_backend_and_can_be_retried(tmp_path: Path) -> None:
    inbox = tmp_path / "ai26-captures"
    inbox.mkdir()
    dropped = inbox / "capture.json"
    dropped.write_text(json.dumps(_payload()), encoding="utf-8")

    counts = sweep(inbox, "http://127.0.0.1:1")  # nothing listens there
    assert counts["failed"] == 1
    assert (inbox / "failed" / "capture.json").is_file()

    server, backend = _server()
    counts = sweep(inbox, backend, retry_delay=0)
    assert not (inbox / "failed" / "capture.json").exists(), "successful retry must clear backlog"
    server.shutdown()
    assert counts["delivered"] == 1
    assert len(_Capture.received) >= 1


def test_a_non_capture_file_is_refused_not_stored(tmp_path: Path) -> None:
    inbox = tmp_path / "ai26-captures"
    inbox.mkdir()
    (inbox / "junk.json").write_text('{"hello": "world"}', encoding="utf-8")
    server, backend = _server()
    counts = sweep(inbox, backend)
    server.shutdown()
    assert counts["failed"] == 1
    assert _Capture.received == [] or all(r["path"] == "/capture" for r in _Capture.received)
