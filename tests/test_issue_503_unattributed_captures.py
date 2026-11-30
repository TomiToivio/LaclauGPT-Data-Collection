"""Undeclared X captures and the machine label they carry (issue #503).

Two rules, both synthetic:

* a capture that matches no declared study account is kept as evidence but never becomes an
  analysis input, and it carries the handle the browser was actually on;
* the runtime ``LACLAUGPT_MACHINE`` is authoritative in provenance, while a label an older build
  wrote stays beside it so a per-host audit can see the discrepancy.
"""

from __future__ import annotations

import pytest

from laclaugpt_data_collection.distributed_capture import stamp_machine
from laclaugpt_data_collection.handoff import build_handoff
from laclaugpt_data_collection.realtime import RealtimePolicy, analysis_eligibility


def _record(**source_overrides):
    source = {
        "platform": "x",
        "author": "someone",
        "created_at": "2026-11-28T10:00:00+00:00",
        "arena": "",
    }
    source.update(source_overrides)
    return {
        "source_url": "https://x.com/someone/status/1234567890",
        "source": source,
        "content": {"text": "Synthetic post text."},
        "collection_id": "ai26",
        "project_id": "ai26",
    }


def test_an_unattributed_capture_is_never_analysis_eligible() -> None:
    eligible, reason = analysis_eligibility(_record(unattributed=True), RealtimePolicy.ai26())
    assert eligible is False
    assert reason == "undeclared_x_account"


def test_the_handoff_envelope_says_why_it_was_excluded() -> None:
    envelope = build_handoff(_record(unattributed=True), project_id="ai26")
    assert envelope["status"] == "excluded"
    assert envelope["reason"] == "undeclared_x_account"


def test_a_declared_capture_is_unaffected() -> None:
    record = _record(arena="elites")
    assert analysis_eligibility(record, RealtimePolicy.ai26()) == (True, "eligible")
    assert build_handoff(record, project_id="ai26")["status"] == "ready"


def test_the_observed_handle_survives_without_becoming_a_sampled_source() -> None:
    record = _record(unattributed=True, observed_handle="someone")
    envelope = build_handoff(record, project_id="ai26")
    assert record["source"]["observed_handle"] == "someone"
    # No arena is invented for a handle the study never declared.
    assert envelope["arena"] == ""
    assert envelope["status"] == "excluded"


def test_the_runtime_machine_label_wins_and_the_old_one_is_kept() -> None:
    metadata = {"machine": "laptop", "project_id": "ai26"}
    stamp_machine(metadata, "custom")
    assert metadata["machine"] == "custom"
    assert metadata["machine_as_recorded"] == "laptop"


def test_a_matching_machine_label_records_no_discrepancy() -> None:
    metadata = {"machine": "custom"}
    stamp_machine(metadata, "custom")
    assert metadata["machine"] == "custom"
    assert "machine_as_recorded" not in metadata


def test_stamping_a_record_that_never_had_a_label_is_plain() -> None:
    metadata: dict[str, str] = {}
    stamp_machine(metadata, "custom")
    assert metadata == {"machine": "custom"}


def test_capture_mirror_and_mongo_keep_exclusion(tmp_path, monkeypatch):
    import json
    import sys
    from types import SimpleNamespace

    import mongomock

    from laclaugpt_data_collection.ai26_browser import JsonlDistributedMirror
    from laclaugpt_data_collection.config import Settings
    from tests.fixtures import x_synthetic
    from tests.test_capture_pipeline import _handler, _ServerFixture

    client = mongomock.MongoClient()
    monkeypatch.setitem(sys.modules, "pymongo", SimpleNamespace(MongoClient=lambda *a, **k: client))
    private = tmp_path / "private"
    private.mkdir()
    study = private / "ai26.yaml"
    study.write_text("study: ai26\nwindow: {start: 2026-09-01, end: 2026-12-31}\n")
    root = tmp_path / "data"
    server = _ServerFixture(root, tmp_path)
    server.cfg.study = "ai26"
    server.cfg.collection_policy["fetch_external_links_as_web_sources"] = True
    server.project_id = "ai26"
    server.stats["x_unattributed"] = 0
    handler = _handler(server)
    monkeypatch.setattr(handler, "_fetch_web_children", lambda _: pytest.fail("unmatched parent"))
    assert handler._process_capture({
        "platform": "x", "platform_url": "https://x.com/unknown",
        "api_url": "https://x.com/i/api/graphql/q/UserTweets", "body": x_synthetic.TIMELINE,
    }) == 1
    row = json.loads((root / "normalized" / "x.jsonl").read_text())
    assert row["source"]["raw_metadata"]["unattributed"] is True
    assert row["source"]["raw_metadata"]["observed_handle"] == "unknown"
    assert row["provenance"][0]["metadata"]["machine"] == "custom"
    assert server.stats["x_unattributed"] == 1
    # A legacy #505 row with the invalid top-level flags must not wedge replay.
    legacy = _record(unattributed=True, observed_handle="someone")
    legacy["source"].pop("arena")
    with (root / "normalized" / "x.jsonl").open("a") as handle:
        handle.write(json.dumps(legacy) + "\n")
    settings = Settings(
        _env_file=None, project_id="ai26", machine="custom", run_id="synthetic-run",
        record_backend="mongodb", mongodb_uri="mongodb://example.invalid",
        mongodb_database="synthetic", private_config_dir=private,
    )
    mirror = JsonlDistributedMirror(settings, study_config=study, data_root=root)
    assert mirror.scan_once() == {"scanned": 2, "synced": 2, "rejected": 0}
    documents = list(client["synthetic"]["ai26__records"].find())
    assert len(documents) == 2
    for stored in documents:
        assert stored["source"]["raw_metadata"]["unattributed"] is True
        assert stored["handoff"]["status"] == "excluded"
        assert stored["handoff"]["reason"] == "undeclared_x_account"
        assert stored["provenance"][0]["metadata"]["machine"] == "custom"
