"""An undated Eduskunta speech is kept, and its missing date is stated (#741).

Two defects kept the parliamentary arena at zero records even though the collector ran every six
hours and exited 0:

1. A speech whose `puheenvuoro.aloitushetki` is null was rejected outright — text, speaker and
   identity discarded because one field was empty. Most of the 2009 session in the index has a null
   start time, which is why the scan produced "malformed_speeches_dropped" and no records.
2. A page on which nothing was new was treated as a repeated page and ended the scan. Because the
   quick search is relevance-ordered, three mostly-rejected pages were enough to stop a scan whose
   reported total was 94 107 items.

The rule: keep the evidence, never invent the date, and only call a page repeated when it is the
same page.
"""

from __future__ import annotations

from laclaugpt_data_collection.collectors.eduskunta import speech_record


def _item(
    speech_id: str,
    *,
    text: str = "Arvoisa puhemies, esitän seuraavaa.",
    aloitushetki: str | None = "2026-10-13T12:18:38+00:00",
    year: str = "2026",
) -> dict:
    return {
        "id": speech_id,
        "type": "Puheenvuoro",
        "puheenvuoro": {
            "id": speech_id,
            "puheenvuoro": text,
            "aloitushetki": aloitushetki,
            "valtiopaiva": f"{year} vp",
            "valtiopaivavuosi": year,
            "taysistuntonumero": "99",
            "puhuja": {"henkilonro": "1234", "etunimi": "Esimerkki", "sukunimi": "Kansanedustaja"},
            "asia": {"fi": {"nimeketeksti": "Kysymys tekoälystä"}},
        },
    }


# ---------------------------------------------------------------------------------------------
# 1. A missing start time no longer discards the speech
# ---------------------------------------------------------------------------------------------


def test_a_dated_speech_is_unchanged():
    record = speech_record(_item("PUH 99/2026/1/1/2/1"), "tekoäly")
    assert record.source.created_at == "2026-10-13T12:18:38+00:00"
    meta = record.provenance[0].metadata if record.provenance else {}
    assert meta.get("date_source") == "aloitushetki"


def test_an_undated_speech_is_kept_without_an_invented_date():
    record = speech_record(_item("PUH 99/2009/2/74/75/1", aloitushetki=None, year="2009"), "tekoäly")
    assert record.source.created_at in (None, ""), "a missing date must not become the capture clock"
    # The capture clock is a different fact and is still recorded.
    assert record.source.collected_at
    assert record.content.text
    meta = (record.provenance[0].metadata if record.provenance else {})
    assert meta.get("date_source") == "valtiopaivavuosi"
    assert meta.get("valtiopaivavuosi") == "2009"


def test_a_speech_with_no_date_at_all_is_still_kept():
    item = _item("PUH 99/1999/1/1/1/1", aloitushetki=None, year="")
    record = speech_record(item, "tekoäly")
    meta = (record.provenance[0].metadata if record.provenance else {})
    assert meta.get("date_source") == "missing"
    assert record.content.text
