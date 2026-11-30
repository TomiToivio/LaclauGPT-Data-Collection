"""Undeclared X captures and the machine label they carry (issue #503).

Two rules, both synthetic:

* a capture that matches no declared study account is kept as evidence but never becomes an
  analysis input, and it carries the handle the browser was actually on;
* the runtime ``LACLAUGPT_MACHINE`` is authoritative in provenance, while a label an older build
  wrote stays beside it so a per-host audit can see the discrepancy.
"""

from __future__ import annotations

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
