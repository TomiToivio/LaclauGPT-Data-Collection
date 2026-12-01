"""The Eduskunta collector must read the speech, not the search engine (#558).

Every rule here exists because the convenient alternative stores something that is not the parliament's words:
the highlight field instead of the speech, the chair's interruption attributed to the member, a permalink that
was never observed, or a second copy of an amended speech. The fixture below is synthetic but shaped exactly
like the live response, whose contract was verified against the API on 2026-12-01.
"""

from __future__ import annotations

import httpx
import pytest

from laclaugpt_data_collection.eduskunta import (
    PaginationError,
    fetch_page,
    iter_speeches,
    normalise_party,
    parse_speech,
    speech_identity,
    to_record,
)

SPEECH_TEXT = (
    "Arvoisa puhemies, hallituksen tulevaisuusselonteko nostaa esiin tekoälyn merkityksen Suomen "
    "kilpailukyvylle. Meidän on panostettava osaamiseen ja tutkimukseen."
)


def result(
    *,
    speech_id: str = "PUH 99/2025/5/1/3",
    outer_id: str | None = None,
    text: str = SPEECH_TEXT,
    with_chair: bool = True,
    genre: tuple[str, str] = ("R", "Ryhmäpuheenvuoro"),
) -> dict:
    return {
        "id": outer_id or speech_id,
        "type": "Puheenvuoro",
        "puheenvuoro": {
            "id": speech_id,
            "tunnus": {"fi": "PTK 99/2025 vp", "sv": "PR 99/2025 rd"},
            "tila": "Hyväksytty",
            "puheenvuorotyyppikoodi": genre[0],
            "puheenvuorotyyppinimi": genre[1],
            "valtiopaiva": "2025",
            "valtiopaivavuosi": "2025",
            "taysistuntonumero": "99",
            "asia": {
                "fi": {
                    "eduskuntatunnus": "VNS 7/2025 vp",
                    "nimeketeksti": "Valtioneuvoston tulevaisuusselonteko",
                    "asiatyyppi": "VNS",
                }
            },
            "poytakirjanasiankohta": {
                "fi": {"asianumero": "5", "nimeketeksti": "Tulevaisuusselonteko"}
            },
            "asiakirjaviitteet": ["VNS 7/2025 vp"],
            "puhuja": {
                "henkilonro": "1530",
                "etunimi": "Kaisa",
                "sukunimi": "Garedew",
                "asema": None,
                "lisatieto": "ps",
                "eduskuntaryhma_tunnus": "PS01~PERUSSUOMALAISTEN EDUSKUNTARYHMÄ",
            },
            "aloitushetki": "2025-10-21T11:16:12+00:00",
            "lopetushetki": "2025-10-21T11:21:10+00:00",
            "puheenvuoro": text,
            "puheenvuoroXml": "<puheenvuoro/>",
            "_highlightResult": None,
        },
        "puheenjohtajanRepliikki": (
            {
                "henkilonro": "999",
                "etunimi": "Paula",
                "sukunimi": "Risikko",
                "repliikki": "Pyydän jatkamaan.",
            }
            if with_chair
            else None
        ),
    }


class TestParsing:
    def test_the_speech_text_comes_from_the_speech_field(self):
        speech = parse_speech(result())

        assert speech is not None
        assert speech.text_fi == SPEECH_TEXT

    def test_a_row_with_no_speech_text_is_not_a_speech(self):
        assert parse_speech(result(text="")) is None

    def test_a_row_that_is_not_a_speech_is_skipped(self):
        row = result()
        row["type"] = "Kansanedustaja"

        assert parse_speech(row) is None

    def test_the_speaker_and_the_group_are_read_as_stored(self):
        speech = parse_speech(result())

        assert speech is not None
        assert speech.speaker_person_id == "1530"
        assert speech.speaker_name == "Kaisa Garedew"
        assert (
            speech.speaker_role == ""
        )  # asema is null in the fixture and stays empty rather than invented
        assert speech.group_id.startswith("PS01~")
        assert speech.started_at == "2025-10-21T11:16:12+00:00"

    def test_the_chair_is_kept_apart_from_the_speaker(self):
        speech = parse_speech(result())

        assert speech is not None
        assert speech.chair_name == "Paula Risikko"
        assert speech.chair_text == "Pyydän jatkamaan."
        assert "Pyydän jatkamaan" not in speech.text_fi

    def test_the_speech_number_is_the_identity(self):
        speech = parse_speech(result())

        assert speech is not None
        assert speech_identity({"id": speech.speech_id}) == "PUH 99/2025/5/1/3"

    def test_a_speech_without_its_number_has_no_identity(self):
        with pytest.raises(ValueError):
            speech_identity({"id": ""})

    def test_an_outer_id_that_disagrees_with_the_speech_is_preserved_for_audit(self):
        speech = parse_speech(result(outer_id="DIFFERENT"))

        assert speech is not None
        assert speech.outer_result_id == "DIFFERENT"
        assert speech.speech_id == "PUH 99/2025/5/1/3"


class TestParty:
    def test_a_group_identifier_resolves_to_the_party_in_both_languages(self):
        party = normalise_party("PS01~PERUSSUOMALAISTEN EDUSKUNTARYHMÄ", "ps")

        assert party["party_en"] == "Finns Party"
        assert party["party_fi"] == "Perussuomalaiset"
        assert party["resolved"] == "true"
        assert party["raw_descriptor"] == "ps"

    def test_an_unknown_group_is_left_unresolved_rather_than_guessed(self):
        party = normalise_party("XX99~TUNTEMATON", "")

        assert party["resolved"] == "false"
        assert party["party_en"] == ""
        assert party["group_key"] == "XX99"

    def test_no_group_at_all_does_not_produce_a_party(self):
        assert normalise_party("", "")["party_en"] == ""


class TestRecord:
    def test_the_identity_is_an_eduskunta_uri_not_an_invented_permalink(self):
        record = to_record(parse_speech(result()))

        assert record["source_url"] == "eduskunta:PUH 99/2025/5/1/3"

    def test_the_finnish_text_and_language_are_preserved(self):
        record = to_record(parse_speech(result()))

        assert record["content"]["text"] == SPEECH_TEXT
        assert record["content"]["language"] == "fi"
        assert record["source"]["language"] == "fi"

    def test_the_publication_time_is_the_speech_start(self):
        record = to_record(parse_speech(result()))

        assert record["source"]["created_at"] == "2025-10-21T11:16:12+00:00"

    def test_the_chair_utterance_travels_beside_the_speech(self):
        record = to_record(parse_speech(result()))

        assert record["source"]["raw_metadata"]["chair"]["name"] == "Paula Risikko"
        assert record["source"]["raw_metadata"]["chair"]["text"] == "Pyydän jatkamaan."

    def test_translation_is_marked_pending_rather_than_assumed(self):
        record = to_record(parse_speech(result()))

        assert record["source"]["raw_metadata"]["translation"]["state"] == "pending"

    def test_the_record_says_which_field_the_text_came_from(self):
        record = to_record(parse_speech(result()))

        assert record["provenance"][0]["metadata"]["text_field"] == "puheenvuoro.puheenvuoro"


class FakeClient:
    """Pages prepared up front, so pagination can be tested without a network."""

    def __init__(self, pages: list[dict], *, fail_first: int = 0, status: int = 200) -> None:
        self.pages = pages
        self.calls: list[dict] = []
        self.fail_first = fail_first
        self.status = status

    def post(self, url: str, json: dict, headers: dict | None = None) -> httpx.Response:
        self.calls.append(json)
        if self.fail_first > 0:
            self.fail_first -= 1
            return httpx.Response(503, json={}, request=httpx.Request("POST", url))
        index = json["startFromIndex"]
        page = self.pages[min(index // max(json["maxResults"], 1), len(self.pages) - 1)]
        return httpx.Response(self.status, json=page, request=httpx.Request("POST", url))


def page(results: list[dict], *, start: int, total: int, actual: int | None = None) -> dict:
    return {
        "searchMetadata": {
            "totalResultCount": total,
            "actualResultCount": actual if actual is not None else len(results),
            "requestedResultCount": len(results),
            "startFromIndex": start,
        },
        "results": results,
    }


class TestPagination:
    def test_two_pages_are_walked_to_the_reported_total(self):
        client = FakeClient(
            [
                page([result(speech_id="PUH 1/2025/1/1/1")], start=0, total=2),
                page([result(speech_id="PUH 2/2025/1/1/1")], start=1, total=2),
            ]
        )

        speeches = list(iter_speeches(client, max_results=1))

        assert [s.speech_id for s in speeches] == ["PUH 1/2025/1/1/1", "PUH 2/2025/1/1/1"]

    def test_an_empty_page_stops_the_walk(self):
        client = FakeClient([page([], start=0, total=10)])

        assert list(iter_speeches(client, max_results=1)) == []

    def test_the_same_page_twice_is_refused_rather_than_looped(self):
        repeated = page([result()], start=0, total=926)
        client = FakeClient([repeated, repeated])

        with pytest.raises(PaginationError):
            list(iter_speeches(client, max_results=1))

    def test_a_speech_repeated_across_different_pages_is_yielded_once(self):
        # The second page is a genuinely different page that happens to include the first page's speech — which
        # is what an overlapping rescan looks like — so it must dedupe, not look like a stuck cursor.
        client = FakeClient(
            [
                page([result(speech_id="PUH 1/2025/1/1/1")], start=0, total=3),
                page(
                    [result(speech_id="PUH 1/2025/1/1/1"), result(speech_id="PUH 2/2025/1/1/1")],
                    start=1,
                    total=3,
                ),
            ]
        )

        speeches = list(iter_speeches(client, max_results=1))

        assert [s.speech_id for s in speeches] == ["PUH 1/2025/1/1/1", "PUH 2/2025/1/1/1"]

    def test_a_server_error_is_retried_before_giving_up(self):
        client = FakeClient([page([result()], start=0, total=1)], fail_first=1)

        speeches = list(iter_speeches(client, max_results=1, retries=3, sleep=lambda _: None))

        assert len(speeches) == 1
        assert len(client.calls) == 2

    def test_a_refused_request_is_not_retried(self):
        client = FakeClient([page([result()], start=0, total=1)], status=400)

        with pytest.raises(RuntimeError):
            fetch_page(client, start=0, retries=3, sleep=lambda _: None)
        assert len(client.calls) == 1

    def test_a_malformed_row_costs_only_that_row(self):
        broken = {"id": "x", "type": "Puheenvuoro", "puheenvuoro": {"id": "PUH BAD"}}
        client = FakeClient([page([broken, result()], start=0, total=2)])

        speeches = list(iter_speeches(client, max_results=2))

        assert [s.speech_id for s in speeches] == ["PUH 99/2025/5/1/3"]
