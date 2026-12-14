"""FI27 parliamentary cycle (issue #614) is a scheduler, not a second collector.

Every rule here protects one thing: the cycle must add parliamentary speech to
FI27 without inventing a new storage path, a new parser or a new sampling frame.
So the tests pin the rotation (no term is starved by a restarted timer), the
window floor (a speech from before the study window is not silently folded in),
the dedupe (a second cycle of the same query writes nothing), and the payload
shape the shared sink already understands.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from laclaugpt_data_collection.fi27_eduskunta_cycle import (
    codebook_queries,
    cycle_slot,
    run_cycle,
    select_queries,
    window_start,
)

ROOT = Path(__file__).resolve().parents[1]
CODEBOOK = ROOT / "configs" / "studies" / "fi27.collection-codebook.yaml"

SPEECH = (
    "Arvoisa puhemies, ilmastonmuutos on aikamme suurin turvallisuusuhka ja "
    "eduskunnan on päätettävä päästövähennyksistä."
)


def quick_search_response(offset: int, page_size: int, total: int, dates: list[str]) -> dict:
    items = []
    for index, stamp in enumerate(dates):
        number = offset + index
        speech_id = f"PUH 99/2026/{number}/1/1"
        items.append({
            "id": speech_id,
            "type": "Puheenvuoro",
            "puheenvuoro": {
                "id": speech_id,
                "puheenvuoro": SPEECH,
                "aloitushetki": stamp,
                "puhuja": {"henkilonro": "123", "etunimi": "Testi", "sukunimi": "Edustaja"},
                "tunnus": {"fi": "PTK 99/2026 vp", "sv": "PR 99/2026 rd"},
                "taysistuntonumero": "99",
                "valtiopaiva": "2026 vp",
                "asia": {"fi": {"eduskuntatunnus": "VNS 7/2026 vp", "nimeketeksti": "Testiasia"}},
            },
        })
    return {
        "searchMetadata": {
            "totalResultCount": total,
            "actualResultCount": len(items),
            "requestedResultCount": page_size,
            "startFromIndex": offset,
        },
        "results": items,
    }


class FakeRecords:
    def __init__(self, existing: set[str] | None = None) -> None:
        self.existing = existing or set()

    def contains(self, source_url: str, *, collection_id: str | None = None) -> bool:
        return source_url in self.existing


class FakeSink:
    def __init__(self, existing: set[str] | None = None) -> None:
        self.records = FakeRecords(existing)
        self.payloads: list[dict] = []

    def ingest_with_status(self, payload: dict) -> tuple[dict, bool]:
        self.payloads.append(payload)
        return payload, True


class FakeSettings:
    project_id = "fi27"
    caller = "systemd-timer"
    execution = "systemd"
    run_id = "fi27-eduskunta-test"


def test_codebook_terms_are_the_fi27_finnish_discovery_terms() -> None:
    queries = codebook_queries(CODEBOOK)
    assert "tekoäly" in queries and "eduskunta" in queries
    assert all(term.strip() == term and term for term in queries)


def test_rotation_covers_every_term_before_repeating() -> None:
    queries = [f"q{index}" for index in range(7)]
    seen: list[str] = []
    for slot in range(3):
        batch = select_queries(queries, per_cycle=3, slot=slot)
        assert len(batch) == 3
        seen.extend(batch)
    assert set(seen) == set(queries)


def test_rotation_is_stateless_and_stable_for_the_same_slot() -> None:
    queries = ["a", "b", "c", "d"]
    assert select_queries(queries, per_cycle=2, slot=1) == select_queries(queries, per_cycle=2, slot=1)
    assert select_queries(queries, per_cycle=9, slot=0) == queries  # capped at the term count


def test_slot_changes_every_six_hours() -> None:
    start = datetime(2026, 12, 6, 0, 0, tzinfo=timezone.utc)
    later = datetime(2026, 12, 6, 5, 59, tzinfo=timezone.utc)
    next_cycle = datetime(2026, 12, 6, 6, 0, tzinfo=timezone.utc)
    assert cycle_slot(start) == cycle_slot(later)
    assert cycle_slot(next_cycle) == cycle_slot(start) + 1


def test_window_start_is_read_from_the_study_config(tmp_path: Path) -> None:
    config = tmp_path / "study.yaml"
    config.write_text("study: fi27\nwindow:\n  start: 2026-12-01\n  end: 2030-12-31\n", encoding="utf-8")
    assert window_start(config) == datetime(2026, 12, 1, tzinfo=timezone.utc)


def test_cycle_writes_only_in_window_new_speeches_with_sink_payload_shape() -> None:
    sink = FakeSink()
    dates = ["2026-10-15T16:01:37+00:00", "2026-09-01T09:00:00+00:00"]
    fetch = lambda payload: quick_search_response(  # noqa: E731
        int(payload["startFromIndex"]), int(payload["maxResults"]), 2, dates)

    summary = run_cycle(
        settings=FakeSettings(),  # type: ignore[arg-type]
        sink=sink,  # type: ignore[arg-type]
        queries=["ilmasto"],
        collection_id="fi27",
        max_pages=1,
        write_limit=10,
        floor=datetime(2026, 10, 1, tzinfo=timezone.utc),
        fetch=fetch,
        sleep=lambda _: None,
    )

    assert summary["records_scanned"] == 2
    assert summary["records_written"] == 1
    assert summary["skipped_before_window"] == 1
    payload = sink.payloads[0]
    assert payload["collection_id"] == "fi27"
    assert payload["arena"] == "parliamentary"
    assert payload["source"]["source_type"] == "parliamentary_speech"
    assert payload["provenance"][-1]["metadata"]["caller"] == "systemd-timer"
    assert payload["provenance"][-1]["run_id"] == "fi27-eduskunta-test"


def test_second_cycle_of_the_same_query_writes_nothing() -> None:
    existing = {"urn:fi:eduskunta:speech:PUH%2099%2F2026%2F0%2F1%2F1"}
    sink = FakeSink(existing=existing)
    fetch = lambda payload: quick_search_response(0, 1, 1, ["2026-10-15T17:03:23+00:00"])  # noqa: E731

    summary = run_cycle(
        settings=FakeSettings(),  # type: ignore[arg-type]
        sink=sink,  # type: ignore[arg-type]
        queries=["ilmasto"],
        collection_id="fi27",
        max_pages=1,
        write_limit=10,
        floor=datetime(2026, 10, 1, tzinfo=timezone.utc),
        fetch=fetch,
        sleep=lambda _: None,
    )

    assert summary["skipped_existing"] == 1
    assert summary["records_written"] == 0


def test_api_failure_is_a_partial_cycle_not_a_crash() -> None:
    import httpx

    def broken(_payload: dict) -> dict:
        raise httpx.ConnectError("no route")

    summary = run_cycle(
        settings=FakeSettings(),  # type: ignore[arg-type]
        sink=FakeSink(),  # type: ignore[arg-type]
        queries=["ilmasto"],
        collection_id="fi27",
        max_pages=1,
        write_limit=10,
        floor=None,
        fetch=broken,
        sleep=lambda _: None,
    )

    assert summary["status"] == "partial"
    assert summary["records_written"] == 0
    assert summary["errors"] and "ConnectError" in summary["errors"][0]


def test_a_capped_cycle_that_only_meets_old_records_is_not_a_failure() -> None:
    """A capped search with nothing new is the collector's steady state, not a fault.

    Measured on NooPunk (run fi27-eduskunta-20261208T175016Z): 96 records scanned, 83
    outside the study window, 13 already stored, 0 written — and the unit failed every
    six hours because `page_cap_reached` is true on almost every cycle (the wrapper runs
    `--max-pages 3`). Coverage stays visible in `warnings`; the exit code no longer
    reports it as breakage.
    """
    sink = FakeSink()
    def fetch(payload: dict) -> dict:
        return quick_search_response(
            int(payload["startFromIndex"]), 20, 93221,
            ["2026-09-01T09:00:00+00:00"],
        )
    summary = run_cycle(
        settings=FakeSettings(), sink=sink, queries=["tekoäly"], collection_id="ai26",
        max_pages=1, write_limit=10,
        floor=datetime(2026, 12, 1, tzinfo=timezone.utc),
        fetch=fetch, sleep=lambda _: None,
    )
    assert summary["records_written"] == 0
    assert summary["page_cap_reached"] is True
    assert summary["skipped_before_window"] == 1
    assert summary["status"] == "ok"
    assert any("coverage not exhaustive" in w for w in summary["warnings"])
    assert summary["records_entered"] == 0


def test_a_capped_cycle_that_returns_no_records_at_all_stays_degraded() -> None:
    sink = FakeSink()
    def fetch(payload: dict) -> dict:
        return quick_search_response(int(payload["startFromIndex"]), 0, 93221, [])
    summary = run_cycle(
        settings=FakeSettings(), sink=sink, queries=["tekoäly"], collection_id="ai26",
        max_pages=1, write_limit=10,
        floor=datetime(2026, 12, 1, tzinfo=timezone.utc),
        fetch=fetch, sleep=lambda _: None,
    )
    assert summary["records_scanned"] == 0
    assert summary["status"] == "degraded"
    assert any("retrieved no usable record" in w for w in summary["warnings"])


def test_a_capped_cycle_where_every_record_is_rejected_stays_degraded() -> None:
    sink = FakeSink()
    def fetch(payload: dict) -> dict:
        # A speech with no text is still rejected by the parser; with nothing stored and nothing
        # inside the window, the cycle has no explanation for writing zero. (Since #741 a missing
        # start time is kept as an undated record instead of being rejected, so the malformation
        # this test needs is a missing speech body.)
        response = quick_search_response(int(payload["startFromIndex"]), 1, 1, ["2026-12-02T09:00:00+00:00"])
        response["results"][0]["puheenvuoro"]["puheenvuoro"] = ""
        return response
    summary = run_cycle(
        settings=FakeSettings(), sink=sink, queries=["tekoäly"], collection_id="ai26",
        max_pages=1, write_limit=10, floor=None,
        fetch=fetch, sleep=lambda _: None,
    )
    assert summary["records_written"] == 0
    assert summary["records_rejected"] >= 1
    assert summary["status"] == "degraded"
    assert any("coverage unverified" in w for w in summary["warnings"])
