import httpx
import pytest

from laclaugpt_data_collection.collectors.eduskunta import _request, scan_speeches, speech_record
from laclaugpt_data_collection.handoff import build_handoff
from laclaugpt_data_collection.models import CanonicalRecord


def item(identity="PUH 99/2025/5/1/3", name="Garedew", alias="ps"):
    return {"type": "Puheenvuoro", "id": identity, "_snippetResult": "truncated",
            "puheenvuoro": {
                "id": identity, "puheenvuoro": "Arvoisa puhemies! Tekoäly.",
                "puhuja": {"henkilonro": 1530, "etunimi": "Kaisa", "sukunimi": name,
                           "asema": None, "lisatieto": alias,
                           "eduskuntaryhma_tunnus": "PS01~PERUSSUOMALAISTEN EDUSKUNTARYHMÄ"},
                "aloitushetki": "2025-10-21T11:16:12+00:00", "lopetushetki": "2025-10-21T11:21:10+00:00",
                "tunnus": {"fi": "PTK 99/2025 vp"}, "asia": {"fi": {"eduskuntatunnus": "VNS 7/2025 vp"}},
                "poytakirjanasiankohta": {"fi": {"numero": "5"}},
                "puheenjohtajanRepliikki": {"text": "Next speaker"},
            }}


def test_mapping():
    record = speech_record(item(), "tekoäly")
    canonical = CanonicalRecord.model_validate(record.model_dump())
    assert canonical.content.text == "Arvoisa puhemies! Tekoäly."
    assert canonical.source.author == "Kaisa Garedew"
    assert canonical.source.language == "fi"
    assert canonical.source.raw_metadata["speaker_id"] == "FI-Eduskunta:1530"
    assert canonical.source.raw_metadata["party_candidate"]["english"] == "Finns Party"
    assert canonical.source.raw_metadata["official_permalink"] is None
    assert canonical.source.raw_metadata["chair_utterance"]["text"] == "Next speaker"
    assert not canonical.content.media_references
    assert speech_record(item(alias=""), "tekoäly").source.raw_metadata["party_candidate"] is None
    assert build_handoff(canonical.model_dump(), project_id="ai26")["status"] != "ready"


def test_pages(monkeypatch):
    monkeypatch.setattr("laclaugpt_data_collection.collectors.eduskunta.time.sleep", lambda _: None)
    a, b = item(), item("PUH 99/2025/5/1/1", "Orpo", "kok")
    offsets = []
    def fetch(payload):
        offset = payload["startFromIndex"]
        offsets.append(offset)
        return {"searchMetadata": {"actualResultCount": 1, "totalResultCount": 2,
                                   "startFromIndex": offset}, "results": [a if offset == 0 else b]}
    result = scan_speeches(fetch, page_size=1)
    assert offsets == [0, 1]
    assert len(result.records) == 2
    repeated = scan_speeches(lambda _: {"searchMetadata": {"actualResultCount": 1,
                                                            "totalResultCount": 926}, "results": [a]})
    assert len(repeated.records) == 1
    assert repeated.warnings
    assert not scan_speeches(lambda _: {"searchMetadata": {"actualResultCount": 0},
                                        "results": []}).records
    with pytest.raises(ValueError):
        scan_speeches(lambda _: {"results": []})


def test_retry(monkeypatch):
    monkeypatch.setattr("laclaugpt_data_collection.collectors.eduskunta.time.sleep", lambda _: None)
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(429 if len(calls) == 1 else 200, json={"results": []})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert _request(client, {"query": "tekoäly"}) == {"results": []}
    assert len(calls) == 2


def test_pending_retry_when_api_unavailable(monkeypatch):
    from laclaugpt_data_collection.collectors import eduskunta, news

    pending = speech_record(item(), "tekoäly")
    def failed(*args, **kwargs):
        raise httpx.ConnectError("unavailable")
    monkeypatch.setattr(eduskunta, "_request", failed)
    monkeypatch.setattr(news, "translate", lambda text, lang: "English")
    result = eduskunta.collect_speeches(query="tekoäly", limit=1, pending=[pending])
    assert result.records[0].source_url == pending.source_url
    assert result.records[0].content.translated_text == "English"
    assert result.records[0].source.raw_metadata["translation_status"] == "complete"


def test_current_handoff():
    from datetime import UTC, datetime

    source = item()
    source["puheenvuoro"]["aloitushetki"] = datetime.now(UTC).isoformat()
    record = speech_record(source, "tekoäly")
    record.content.translated_text = "Madam Speaker! Artificial intelligence."
    assert build_handoff(record.model_dump(), project_id="ai26")["status"] == "ready"


def test_incomplete_empty_page_and_changing_total(monkeypatch):
    monkeypatch.setattr("laclaugpt_data_collection.collectors.eduskunta.time.sleep", lambda _: None)

    def fetch(payload):
        offset = payload["startFromIndex"]
        return {"searchMetadata": {"actualResultCount": int(offset == 0),
                                   "totalResultCount": 3 if offset == 0 else 4,
                                   "startFromIndex": offset},
                "results": [item()] if offset == 0 else []}

    result = scan_speeches(fetch, page_size=1)
    assert len(result.records) == 1
    assert any("changing search total" in warning for warning in result.warnings)
    assert any("empty page" in warning for warning in result.warnings)


def test_outer_chair_and_identity_guard():
    source = item()
    del source["puheenvuoro"]["puheenjohtajanRepliikki"]
    source["puheenjohtajanRepliikki"] = {"text": "Next speaker"}
    record = speech_record(source, "tekoäly")
    assert record.source.raw_metadata["chair_utterance"] == {"text": "Next speaker"}
    assert record.source.raw_metadata["explicit_reply_target"] is None
    with pytest.raises(ValueError):
        speech_record(item("not-a-speech"), "tekoäly")


def test_malformed_warning_identifies_speech_and_field_and_drop_count(monkeypatch):
    monkeypatch.setattr("laclaugpt_data_collection.collectors.eduskunta.time.sleep", lambda _: None)
    broken = item("PUH 1/2026/1/1/1")
    # #741 changed what counts as malformed: an empty start time is now kept (undated, and marked
    # unanalysable) instead of dropped. A speech with no text is still refused.
    broken["puheenvuoro"]["puheenvuoro"] = ""
    response = {"searchMetadata": {"actualResultCount": 2, "totalResultCount": 2, "startFromIndex": 0},
                "results": [broken, item("PUH 2/2026/1/1/1")]}
    result = scan_speeches(lambda _: response, max_pages=1)
    assert len(result.records) == 1
    assert any("PUH 1/2026/1/1/1" in w and "missing speech text" in w for w in result.warnings)
    assert "eduskunta malformed_speeches_dropped=1" in result.warnings
