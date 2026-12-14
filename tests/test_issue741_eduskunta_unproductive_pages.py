"""Issue #741: an unparseable page is not a repeated page.

`scan_speeches` ended the scan on the first page that yielded no *new* records, and called it "repeated
or invalid page". On the live Eduskunta search most items carry `aloitushetki = null` and are correctly
refused, so a page full of them is unproductive without being a repeat — and a 2 853-item search
collapsed to its first page. These tests separate the two events.

The scientific question — whether a speech with no start time may fall back to its session date — is not
answered here: those items still refuse. Only the scan's behaviour on an imperfect page changed.
"""

from __future__ import annotations

import pytest

from laclaugpt_data_collection.collectors.eduskunta import scan_speeches


def valid(identity: str) -> dict:
    return {"type": "Puheenvuoro", "id": identity,
            "puheenvuoro": {
                "id": identity, "puheenvuoro": "Arvoisa puhemies! Tekoäly.",
                "puhuja": {"henkilonro": 1530, "etunimi": "Kaisa", "sukunimi": "Garedew",
                           "asema": None, "lisatieto": "ps",
                           "eduskuntaryhma_tunnus": "PS01~PERUSSUOMALAISTEN EDUSKUNTARYHMÄ"},
                "aloitushetki": "2025-10-21T11:16:12+00:00",
                "lopetushetki": "2025-10-21T11:21:10+00:00",
                "tunnus": {"fi": "PTK 99/2025 vp"},
                "asia": {"fi": {"eduskuntatunnus": "VNS 7/2025 vp"}},
                "poytakirjanasiankohta": {"fi": {"numero": "5"}},
            }}


def undated(identity: str) -> dict:
    """An item the parser cannot read.

    It used to be an item with no start time, because those were refused. Since the undated-speech
    decision (same issue, separate commit) an undated speech is kept and marked unanalysable, so
    this helper now produces a genuinely unparseable item: a speech with no body. The point of
    these tests -- an unparseable page is not a repeated page -- is unchanged.
    """
    raw = valid(identity)
    raw["puheenvuoro"]["puheenvuoro"] = ""
    return raw


def page(items: list[dict], offset: int, total: int) -> dict:
    return {"searchMetadata": {"actualResultCount": len(items), "totalResultCount": total,
                               "startFromIndex": offset},
            "results": items}


def fetcher(pages: dict[int, dict], total: int):
    """Serve the declared pages and an empty page everywhere else, so a scan may run past them."""
    def fetch(payload: dict) -> dict:
        offset = payload["startFromIndex"]
        return pages.get(offset, page([], offset, total))
    return fetch


def test_an_unparseable_page_does_not_end_the_scan():
    """The measured production shape: page 0 all undated, page 1 has a usable speech."""
    pages = {
        0: page([undated(f"PUH 1/2008/1/1/{n}") for n in range(20)], 0, 40),
        20: page([valid("PUH 74/2025/5/1/1")], 20, 40),
    }
    result = scan_speeches(fetcher(pages, 40), page_size=20, max_pages=5)
    assert [record.source_url for record in result.records], "the usable page must be collected"
    assert any("malformed_speeches_dropped=20" in w for w in result.warnings)
    assert not any("repeated" in w for w in result.warnings)


def test_a_genuinely_repeated_page_ends_the_scan_naming_the_repetition():
    repeated = [valid("PUH 99/2025/5/1/1")]
    result = scan_speeches(
        lambda payload: page(repeated, payload["startFromIndex"], 900), page_size=1, max_pages=10)
    assert len(result.records) == 1
    assert any("repeated page" in w for w in result.warnings)
    assert not any("invalid page" in w for w in result.warnings)


def test_unproductive_pages_are_tolerated_up_to_the_bound():
    """Distinct but undated pages are not a repeat; they are counted and bounded."""
    def fetch(payload: dict) -> dict:
        offset = payload["startFromIndex"]
        items = [undated(f"PUH {offset + n}/2008/1/1/{n}") for n in range(20)]
        return page(items, offset, 10_000)

    result = scan_speeches(fetch, page_size=20, max_pages=20, max_empty_pages=3)
    assert not result.records
    assert any("3 consecutive unproductive pages" in w for w in result.warnings)
    assert not any("repeated page" in w for w in result.warnings)


def test_a_productive_page_resets_the_tolerance():
    """One good page in the middle restarts the count, so 2+2 bad pages do not stop the scan."""
    pages = {
        0: page([undated("PUH 1/2008/1/1/1")], 0, 7),
        1: page([undated("PUH 2/2008/1/1/2")], 1, 7),
        2: page([valid("PUH 74/2025/5/1/1")], 2, 7),
        3: page([undated("PUH 3/2008/1/1/3")], 3, 7),
        4: page([undated("PUH 4/2008/1/1/4")], 4, 7),
        5: page([valid("PUH 75/2025/5/1/2")], 5, 7),
    }
    result = scan_speeches(fetcher(pages, 7), page_size=1, max_pages=12, max_empty_pages=3)
    assert len(result.records) == 2


def test_an_out_of_range_tolerance_is_refused():
    with pytest.raises(ValueError):
        scan_speeches(lambda payload: page([], 0, 0), max_empty_pages=0)
    with pytest.raises(ValueError):
        scan_speeches(lambda payload: page([], 0, 0), max_empty_pages=51)
