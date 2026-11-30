"""The AI26 collector answers on both of its documented ports (#494, #502).

The collector is study-profile specific — its own comment says Brazil26 uses 8765 and AI26 uses
8766 — while a fresh install still defaults to 8765. A laptop whose extension targets the other port
looks broken: the backend is healthy and nothing ever arrives. Rather than run two servers over one
state file, the backend relays the spare port to the real one, so either endpoint works.
"""

from __future__ import annotations

import socket
import threading
import time

from laclaugpt_data_collection.ai26_browser import _relay


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _start_echo() -> tuple[int, socket.socket]:
    server = socket.socket()
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("127.0.0.1", 0))
    server.listen(4)

    def serve() -> None:
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            with conn:
                data = conn.recv(1024)
                conn.sendall(b"echo:" + data)

    threading.Thread(target=serve, daemon=True).start()
    return server.getsockname()[1], server


def test_a_relayed_port_reaches_the_real_backend() -> None:
    target_port, target = _start_echo()
    relay_port = _free_port()
    threading.Thread(target=_relay, args=(relay_port, "127.0.0.1", target_port), daemon=True).start()

    deadline = time.time() + 5
    last: Exception | None = None
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", relay_port), timeout=2) as client:
                client.sendall(b"ping")
                assert client.recv(1024) == b"echo:ping"
                break
        except OSError as exc:  # listener may not be bound yet
            last = exc
            time.sleep(0.05)
    else:
        raise AssertionError(f"relay never accepted a connection: {last}")
    target.close()


def test_the_relay_does_not_answer_when_the_backend_is_down() -> None:
    closed_port = _free_port()
    relay_port = _free_port()
    threading.Thread(target=_relay, args=(relay_port, "127.0.0.1", closed_port), daemon=True).start()
    time.sleep(0.2)
    with socket.create_connection(("127.0.0.1", relay_port), timeout=2) as client:
        client.settimeout(2)
        assert client.recv(16) == b"", "a dead backend must close the connection, not fake an answer"
