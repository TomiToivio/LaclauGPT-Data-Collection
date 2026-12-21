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

import mongomock
import pytest

from laclaugpt_data_collection.capture_server import CaptureServer
from laclaugpt_data_collection.de_access import mint_token, token_id_of
from laclaugpt_data_collection.ethnography_session import ManualCapture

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


SID = "a" * 32
URL = "https://x.com/synthetic/status/123"
NOW = datetime(2026, 1, 1, 23, 59, tzinfo=timezone.utc)
SECRET = "synthetic-only"
REPORT = {
    k: "synthetic " + k
    for k in (
        "objective",
        "context",
        "selection",
        "observations",
        "interpretation",
        "exclusions",
        "limitations",
    )
}


def token(owner="writer", project="study", now=NOW):
    return mint_token(
        secret=SECRET, researcher=owner, project=project, dataset="test", session_id=SID, now=now
    )


@pytest.fixture()
def server(tmp_path: Path):
    study = tmp_path / "study.yaml"
    study.write_text(STUDY_YAML, encoding="utf-8")
    db = mongomock.MongoClient().private
    srv = CaptureServer(str(study), str(tmp_path / "data"), host="127.0.0.1", port=0)
    srv.time = NOW
    srv.manual_capture = ManualCapture(
        db,
        project="study",
        dataset="test",
        study="ai26",
        secret=SECRET,
        memberships={"study": ["writer", "other"]},
        revoked=set(),
        approved={URL: ("x", "123", "stable")},
        clock=lambda: srv.time,
    )
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield srv
    srv.shutdown()
    srv.server_close()


def call(srv, action, auth=None, status=200, **kw):
    url = f"http://127.0.0.1:{srv.server_address[1]}/ethnography/session"
    data = json.dumps({"action": action, "study": "ai26", "session": SID, **kw}).encode()
    req = urllib.request.Request(
        url, data=data, headers={"Authorization": "Bearer " + (auth or token())}
    )
    try:
        with urllib.request.urlopen(req, timeout=4) as response:
            assert response.status == status
            return json.load(response)
    except urllib.error.HTTPError as error:
        assert error.code == status


def test_hold_notes_and_resumable_handoff(server):
    service = server.manual_capture
    db = service.db
    call(server, "start")
    with urllib.request.urlopen(f"http://127.0.0.1:{server.server_address[1]}/tour") as page:
        assert json.load(page)["paused"]
    for _ in range(2):
        result = call(server, "observe", url=URL, context="feed")
        assert len(result["items"]) == 1
    for kind in ("account", "post"):
        call(server, "note", kind=kind, text="private", observation=result["items"][0]["id"])
    assert db.manual_account_notes.find_one()["target"] == "stable"
    assert db.manual_post_notes.find_one()["target"] == "123"
    call(server, "submit", manifest="wrong", report=REPORT, status=400)
    server.time += timedelta(minutes=2)
    manifest = call(server, "stop")["manifest"]
    call(server, "observe", url=URL, context="feed", status=400)
    call(server, "submit", manifest="wrong", report=REPORT, status=400)
    call(server, "submit", manifest=manifest, report={}, status=400)
    assert db.collection_jobs.count_documents({}) == 0
    from unittest.mock import patch

    with patch.object(service.jobs, "enqueue", side_effect=OSError):
        call(server, "submit", manifest=manifest, report=REPORT, status=503)
    receipt = call(server, "submit", manifest=manifest, report=REPORT)["receipt"]
    assert call(server, "submit", manifest=manifest, report=REPORT)["receipt"] == receipt
    call(server, "submit", manifest=manifest, report={**REPORT, "objective": "changed"}, status=400)
    assert db.collection_jobs.count_documents({}) == db.manual_reports.count_documents({}) == 1
    assert "private" not in str(db.collection_jobs.find_one())
    assert not service.paused()


def test_scope_and_expiry(server):
    call(server, "start", auth="bad", status=403)
    call(server, "start")
    call(server, "status", auth=token(project="elsewhere"), status=403)
    call(server, "status", auth=token("other"), status=400)
    call(server, "status", session="b" * 32, status=403)
    call(server, "status", study="fi27", status=400)
    call(server, "observe", url="https://x.com/messages", context="feed", status=400)
    call(server, "observe", url=URL, context="feed", raw="x" * 33000, status=413)
    call(server, "observe", url=URL, context="feed", headers={}, status=400)
    bad = token()
    server.manual_capture.revoked.add(token_id_of(bad))
    call(server, "stop", auth=bad, status=403)
    server.time += timedelta(hours=13)
    call(server, "status", status=403)
    call(server, "stop", auth=token(now=server.time), status=400)
    assert not server.manual_capture.db.collection_jobs.find_one()


def test_empty_session(server):
    call(server, "start")
    server.time += timedelta(seconds=3)
    manifest = call(server, "stop")["manifest"]
    call(server, "submit", manifest=manifest, report=REPORT, status=400)
    call(server, "discard")
    assert not server.manual_capture.db.collection_jobs.find_one()


def test_membership_revocation_and_note_identity(server):
    service = server.manual_capture
    call(server, "start")
    item = call(server, "observe", url=URL, context="profile")["items"][0]
    call(server, "note", kind="account", text="private", observation=item["id"])
    assert not service.reviewed_account_notes(token(), "x", "stable")
    service.db.manual_account_notes.update_one({}, {"$set": {"review": "accepted"}})
    renamed = "https://x.com/renamed/status/456"
    service.approved[renamed] = ("x", "456", "stable")
    call(server, "observe", url=renamed, context="profile")
    assert len(service.reviewed_account_notes(token(), "x", service.approved[renamed][2])) == 1
    assert not service.reviewed_account_notes(token(), "instagram", "stable")
    assert not service.reviewed_account_notes(token(), "x", "renamed")
    service.memberships.clear()
    call(server, "status", status=403)


def test_navigation_is_inert_even_if_hold_starts_during_a_tour():
    import shutil
    import subprocess

    if not shutil.which("node"):
        pytest.skip("Node is optional")
    nav = Path(__file__).resolve().parents[1] / "browser/firefox/navigation.js"
    subprocess.run(
        [
            "node",
            "-e",
            """
const assert = require("node:assert/strict");
let next, moves = 0, requests = 0;
global.setInterval = fn => { next = fn; };
global.browser = { tabs: {
  query: async () => [{id:1, url:"https://example.org/"}],
  update: async () => { moves++; },
  sendMessage: async () => { moves++; }
}};
global.LaclauGPTBackend = { request: async () => {
  requests++;
  global.manualHold = true;
  return {ok:true,json:async()=>({active:true,accounts:[{url:"https://example.org/post"}]})};
}};
require(process.argv[1]);
(async () => {
  global.manualHold = true;
  await next();
  assert.equal(requests,0);
  global.manualHold = false;
  await next();
  assert.equal(requests,1);
  assert.equal(moves,0);
})().catch(err=>{console.error(err); process.exitCode=1;});
""",
            str(nav),
        ],
        check=True,
    )
