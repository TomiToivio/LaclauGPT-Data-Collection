"""Synthetic speech fixture with the public API's observed nested structure."""
from datetime import UTC, datetime

import httpx
import pytest

from laclaugpt_data_collection.collectors.eduskunta import parse_speech, scan, translate
from laclaugpt_data_collection.handoff import build_handoff

STAMP = "2026-12-01T05:30:00+00:00"


def hit(number, *, name="Kaisa Garedew", party="ps", date="2026-10-21T11:16:12+00:00"):
    sid = f"PUH 99/2025/5/1/{number}"
    first, last = name.split()
    return {"id": sid, "type": "Puheenvuoro", "_snippetResult": {"puheenvuoro": "truncated"},
        "puheenvuoro": {"id": sid, "puheenvuoro": "  Tekoäly, tutkimus ja työ.\n\nAlkuperäinen teksti.",
            "aloitushetki": date, "tila": "Hyväksytty", "puheenvuorotyyppikoodi": "R",
            "puhuja": {"henkilonro": "1530", "etunimi": first, "sukunimi": last, "asema": None,
                       "lisatieto": party, "eduskuntaryhma_tunnus": "PS01~PERUSSUOMALAISTEN EDUSKUNTARYHMÄ"},
            "asia": {"fi": {"eduskuntatunnus": "VNS 7/2025 vp", "nimeketeksti": "Tulevaisuus"}},
            "poytakirjanasiankohta": {"fi": {"eduskuntatunnus": "PTK 99/2025 vp", "kohtanumero": "5"}},
            "puheenjohtajanRepliikki": {"teksti": "Seuraava puhuja"}, "historiallinen": False}}


def page(offset, hits, total):
    return httpx.Response(200, json={"searchMetadata": {"totalResultCount": total,
        "actualResultCount": len(hits), "requestedResultCount": 20, "startFromIndex": offset}, "results": hits})


def test_mapping_handoff_and_original():
    fixture = hit(3)
    record = parse_speech(fixture, "tekoäly", STAMP)
    assert record.content.text == fixture["puheenvuoro"]["puheenvuoro"]
    assert record.content.language == record.source.language == "fi"
    assert record.source.raw_metadata["party_name_en"] == "Finns Party"
    assert record.source.raw_metadata["speaker_id"] == "FI-Eduskunta:1530"
    assert record.source.raw_metadata["chair_procedural_turn"] == {"teksti": "Seuraava puhuja"}
    assert record.source.raw_metadata["explicit_reply_target"] is None
    assert record.content.translated_text is None
    assert record.source.raw_metadata["translation_status"] == "pending"
    payload = record.model_dump(mode="json")
    payload["collection_id"] = "ai26"
    handoff = build_handoff(payload, project_id="ai26")
    assert handoff["status"] == "ready"
    assert handoff["published_at"] == "2026-10-21T11:16:12+00:00"
    assert not record.content.media_references
    assert parse_speech(fixture, "tekoäly", STAMP).source_url == record.source_url
    assert datetime.fromisoformat(record.source.created_at).tzinfo == UTC


def test_pagination_retry_and_order():
    calls = []
    first = [hit(i) for i in range(2, 22)]
    second = [hit(1, name="Petteri Orpo", party="kok", date="2026-10-21T11:02:29+00:00")]

    def handler(request):
        import json
        offset = json.loads(request.content)["startFromIndex"]
        calls.append(offset)
        if len(calls) == 1:
            return httpx.Response(429)
        return page(offset, first if offset == 0 else second, 21)

    records, warnings = scan(transport=httpx.MockTransport(handler), sleep=lambda _: None)
    assert calls == [0, 0, 20]
    assert len(records) == 21 and not warnings
    assert records[-1].source.author == "Petteri Orpo"
    assert records[-1].source.raw_metadata["keyword_matched_neighbours"]
    assert records[-1].source.raw_metadata["explicit_reply_target"] is None


@pytest.mark.parametrize("mode", ["repeat", "empty", "malformed"])
def test_incomplete_scan_reports_warning(mode):
    def handler(request):
        import json
        offset = json.loads(request.content)["startFromIndex"]
        if not offset:
            return page(0, [hit(1)], 3)
        return page(offset, [hit(1)] if mode == "repeat" else [] if mode == "empty" else [{}], 3 if mode != "malformed" else 2)

    records, warnings = scan(transport=httpx.MockTransport(handler), sleep=lambda _: None)
    assert len(records) == 1 and warnings


def test_missing_party_and_translation_failure(monkeypatch):
    from laclaugpt_data_collection.collectors import news_fi_sv
    record = parse_speech(hit(1, party=""), "tekoäly", STAMP)
    assert record.source.raw_metadata["party_name_en"] is None
    monkeypatch.setattr(news_fi_sv, "translate_markdown", lambda *a, **k: {"status": "failed"})
    assert not translate(record)
    assert record.content.text.startswith("  Tekoäly")
    monkeypatch.setattr(news_fi_sv, "translate_markdown", lambda *a, **k: {"status": "ok", "text": "AI", "backend": "test"})
    assert translate(record)
    assert record.content.translated_text == "AI"
    assert record.content.text.startswith("  Tekoäly")


def test_scheduler_manifest():
    from laclaugpt_data_collection.ai26_laskin_runner import load_non_browser_jobs
    from laclaugpt_data_collection.distributed_jobs import NON_BROWSER_KINDS
    jobs = load_non_browser_jobs("configs/studies/ai26.sources.example.toml")
    row = next(r for r in jobs if r["kind"] == "eduskunta_query")
    assert row["arena"] == "parliamentary" and row["query"] == "tekoäly"
    assert row["kind"] in NON_BROWSER_KINDS
