"""Cross-study discovery is additive, not a membership classifier."""
from datetime import datetime, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from laclaugpt_data_collection.models import CanonicalRecord
from laclaugpt_data_collection.study_discovery import (
    DiscoveryConfig,
    DiscoveryEvent,
    MongoDiscoveryLedger,
    StudyDiscovery,
    load_discovery_config,
)

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


class Records:
    def __init__(self):
        self.rows = {}
        self.writes = 0

    def contains(self, source_url):
        return source_url in self.rows

    def upsert(self, record):
        self.writes += 1
        self.rows[record.source_url] = record
        return True


class Ledger:
    def __init__(self):
        self.events = {}

    def append(self, event):
        if event.event_id in self.events:
            return False
        self.events[event.event_id] = event
        return True


def config(*, enabled=True, fi27=True):
    return DiscoveryConfig.model_validate({
        "enabled": enabled,
        "studies": [
            {
                "study_id": study,
                "version": 1,
                "status": "active" if active else "planned",
                "enabled": active,
                "scope": "synthetic",
                "languages": ["fi", "sv"],
                "sources": [{"source_id": "parliament", "family": "speech", "enabled": True}],
            }
            for study, active in [("ai26", True), ("fi27", fi27)]
        ],
    })


def observe(adapter, study, url, capture="capture-1"):
    return adapter.observe(
        CanonicalRecord(source_url=url),
        study_id=study, source_id="parliament", capture_id=capture, discovered_at=NOW,
    )


def test_overlap_one_capture_two_independent_events():
    records, ledger = Records(), Ledger()
    adapter = StudyDiscovery(config(), records, ledger)
    assert observe(adapter, "ai26", "https://example.invalid/speech?utm_campaign=ai")
    assert observe(adapter, "fi27", "https://example.invalid/speech/")
    assert not observe(adapter, "ai26", "https://example.invalid/speech")
    assert records.writes == 1
    assert len(ledger.events) == 2
    assert {event.study_id for event in ledger.events.values()} == {"ai26", "fi27"}
    assert all("relevance" not in event.model_dump() for event in ledger.events.values())
    assert records.rows["https://example.invalid/speech"].analysis == {}
    assert observe(adapter, "fi27", "https://example.invalid/speech", "capture-2")
    assert records.writes == 1
    assert len(ledger.events) == 3


def test_disabled_and_unknown_sources():
    records, ledger = Records(), Ledger()
    adapter = StudyDiscovery(config(fi27=False), records, ledger)
    assert not observe(adapter, "fi27", "https://example.invalid/speech")
    assert records.writes == 0
    assert not ledger.events
    with pytest.raises(ValueError, match="unknown discovery study"):
        observe(adapter, "unknown", "https://example.invalid/speech")
    disabled = StudyDiscovery(config(enabled=False), records, ledger)
    assert not observe(disabled, "ai26", "https://example.invalid/speech")
    assert records.writes == 0


def test_public_config_is_disabled_and_validates():
    root = Path(__file__).resolve().parents[1]
    public = load_discovery_config(root / "configs/studies/discovery.example.yaml")
    assert not public.enabled
    assert public.source_for("fi27", "parliament") is None
    data = public.model_dump()
    data["studies"][1]["enabled"] = True
    with pytest.raises(ValidationError, match="only active"):
        DiscoveryConfig.model_validate(data)


def test_mongo_sidecar_is_idempotent():
    mongomock = pytest.importorskip("mongomock")
    ledger = MongoDiscoveryLedger(mongomock.MongoClient().test.discovery)
    event = DiscoveryEvent(
        source_url="https://example.invalid/a",
        study_id="ai26", study_version=1, source_id="parliament",
        capture_id="capture", discovered_at=NOW,
    )
    assert ledger.append(event)
    assert not ledger.append(event)
    assert ledger.for_source("https://example.invalid/a/") == [event]
