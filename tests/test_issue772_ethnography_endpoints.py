"""Entry-point tests for the researcher session endpoints (#772).

The session module itself is covered by test_issue_749_ethnography_session.py;
these tests drive the HTTP surface the sidebar uses: token authorization,
hold semantics, tour pausing (no auto-navigation in manual mode), idempotent
report retry, cross-project denial, expiry and malformed input.

Synthetic fixtures and loopback only. No live capture, no real token.
"""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from laclaugpt_data_collection.capture_server import CaptureServer

TOKEN = "synthetic-session-token"
STUDY_YAML = """\
study: ai26
timezone: UTC
window:
  start: '2026-01-01'
  end: '2030-12-31'
platforms:
  x:
    enabled: true
    base_urls:
    - https://x.com/{handle}
media:
  download: false
  storage: filesystem
  verify_checksums: false
groups:
- id: synthetic
  name: Synthetic group
  arena: grassroots
  formation_seed: null
  notes: synthetic fixture
  accounts:
    x:
    - synthetic_account
"""


@pytest.fixture()
def server(tmp_path: Path):
    study = tmp_path / "study.yaml"
    study.write_text(STUDY_YAML, encoding="utf-8")
    srv = CaptureServer(str(study), str(tmp_path / "data"), host="127.0.0.1", port=0)
    srv.session_tokens = {TOKEN: {"project": "ai26", "researcher": "synthetic"}}
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield srv
    srv.shutdown()
    srv.server_close()


def _call(server: CaptureServer, path: str, body: dict | None, token: str | None = TOKEN):
    url = f"http://127.0.0.1:{server.server_address[1]}{path}"
    data = json.dumps(body or {}).encode("utf-8")
    request = urllib.request.Request(url, data=data, method="POST")
    request.add_header("Content-Type", "application/json")
    if token is not None:
        request.add_header("X-LaclauGPT-Session-Token", token)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


def _get(server: CaptureServer, path: str):
    url = f"http://127.0.0.1:{server.server_address[1]}{path}"
    with urllib.request.urlopen(url, timeout=10) as response:
        return json.loads(response.read() or b"{}")


def _start(server, session_id="ab" * 16, project="ai26", study="ai26", ttl_hours=12.0, token=TOKEN):
    return _call(
        server,
        "/ethnography/session",
        {
            "session_id": session_id,
            "project": project,
            "dataset": "synthetic-dataset",
            "researcher": "synthetic",
            "study": study,
            "ttl_hours": ttl_hours,
        },
        token=token,
    )


def _observation(index: int, stable_id: str | None = None, label: str = "@synthetic_account"):
    stable_id = stable_id or f"synthetic-{index}"
    material = f"observation:{index}:{stable_id}:{label}"
    import hashlib

    return {
        "observation_id": hashlib.sha256(material.encode()).hexdigest()[:32],
        "platform": "x",
        "source_url": f"https://x.com/synthetic_account/status/{1000 + index}",
        "target": {"kind": "post", "stable_id": stable_id, "label": label},
        "encounter_index": index,
        "encountered_at": datetime.now(timezone.utc).isoformat(),
    }


def _report(session_study="ai26", author_type="human"):
    now = datetime.now(timezone.utc)
    return {
        "task_id": "synthetic-ethnography-task",
        "report_date": now.date().isoformat(),
        "window_start": (now - timedelta(hours=1)).isoformat(),
        "window_end": (now + timedelta(hours=1)).isoformat(),
        "author": {"type": author_type, "reference": "synthetic-researcher"},
        "studies": [session_study],
        "methods": "synthetic local session",
        "observations": [],
    }


def test_session_endpoints_require_a_live_token(server):
    status, payload = _start(server, token=None)
    assert status == 403 and "token" in payload["error"]
    status, _ = _start(server, token="wrong-token")
    assert status == 403


def test_open_session_pauses_the_tour_until_discarded(server):
    before = _get(server, "/tour")
    assert before["paused"] is False

    status, payload = _start(server)
    assert status == 200 and payload["tour_paused"] is True

    paused = _get(server, "/tour")
    assert paused["paused"] is True
    assert paused["accounts"] == []  # no auto-navigation during manual mode

    session_id = payload["session_id"]
    status, _ = _call(server, "/ethnography/discard", {"session_id": session_id})
    assert status == 200
    assert _get(server, "/tour")["paused"] is False


def test_observations_are_held_until_a_report_is_submitted(server):
    _, started = _start(server)
    sid = started["session_id"]

    for index in (0, 1):
        status, payload = _call(server, "/ethnography/observation", {"session_id": sid, **_observation(index)})
        assert status == 200 and payload["observations"] == index + 1

    # A renamed account is the same target, not a new observation.
    status, payload = _call(
        server,
        "/ethnography/observation",
        {"session_id": sid, **_observation(2, stable_id="synthetic-0", label="@renamed_handle")},
    )
    assert status == 200 and payload["duplicates_ignored"] == 1

    # Nothing is eligible before submit.
    assert _get(server, f"/ethnography/status?session_id={sid}")["released"] is False
    assert _call(server, "/ethnography/report", {"session_id": sid, "report": _report()})[0] == 409

    status, stopped = _call(server, "/ethnography/stop", {"session_id": sid})
    assert status == 200 and stopped["state"] == "stopped_awaiting_report"

    status, receipt = _call(server, "/ethnography/report", {"session_id": sid, "report": _report()})
    assert status == 200 and receipt["state"] == "submitted"
    assert receipt["eligible_observations"] == 2
    assert receipt["already_released"] is False

    status = _get(server, f"/ethnography/status?session_id={sid}")
    assert status["state"] == "submitted"
    # The endpoint issues the release authorization; enqueueing itself is the existing
    # Collection handoff's job, so `released` stays false until that consumer marks it.
    assert status["released"] is False
    assert status["handoff_key"] == receipt["handoff_key"]


def test_lost_acknowledgement_retry_is_idempotent(server):
    _, started = _start(server)
    sid = started["session_id"]
    _call(server, "/ethnography/observation", {"session_id": sid, **_observation(0)})
    _call(server, "/ethnography/stop", {"session_id": sid})

    first = _call(server, "/ethnography/report", {"session_id": sid, "report": _report()})[1]
    second = _call(server, "/ethnography/report", {"session_id": sid, "report": _report()})[1]
    assert second["already_released"] is True
    assert second["handoff_key"] == first["handoff_key"]
    assert second["report_id"] == first["report_id"]


def test_cross_project_and_wrong_study_are_refused(server):
    status, _ = _start(server, project="other-project")
    assert status == 409

    _, started = _start(server)
    sid = started["session_id"]
    _call(server, "/ethnography/stop", {"session_id": sid})
    status, _ = _call(server, "/ethnography/report", {"session_id": sid, "report": _report(session_study="fi27")})
    assert status == 409


def test_expired_session_discards_and_refuses_actions(server):
    _, started = _start(server, ttl_hours=0.0)
    sid = started["session_id"]
    status, payload = _call(server, "/ethnography/observation", {"session_id": sid, **_observation(0)})
    assert status == 409 and "expired" in payload["error"]
    assert server.sessions[sid].state.value == "discarded"


def test_malformed_and_oversized_bodies_are_rejected(server):
    url = f"http://127.0.0.1:{server.server_address[1]}/ethnography/session"
    request = urllib.request.Request(url, data=b"{not json", method="POST")
    request.add_header("Content-Type", "application/json")
    request.add_header("X-LaclauGPT-Session-Token", TOKEN)
    try:
        urllib.request.urlopen(request, timeout=10)
        raise AssertionError("expected 400")
    except urllib.error.HTTPError as exc:
        assert exc.code == 400

    oversized = json.dumps({"session_id": "ab" * 16, "pad": "x" * 300_000}).encode()
    request = urllib.request.Request(url, data=oversized, method="POST")
    request.add_header("Content-Type", "application/json")
    request.add_header("X-LaclauGPT-Session-Token", TOKEN)
    try:
        urllib.request.urlopen(request, timeout=10)
        raise AssertionError("expected 413")
    except urllib.error.HTTPError as exc:
        assert exc.code == 413


def test_empty_session_can_submit_and_releases_nothing(server):
    _, started = _start(server)
    sid = started["session_id"]
    _call(server, "/ethnography/stop", {"session_id": sid})
    status, receipt = _call(server, "/ethnography/report", {"session_id": sid, "report": _report()})
    assert status == 200
    assert receipt["eligible_observations"] == 0
    assert receipt["already_released"] is False
