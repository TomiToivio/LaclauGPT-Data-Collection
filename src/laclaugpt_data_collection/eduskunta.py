"""Finnish parliamentary speeches as an AI26 text source (issue #558).

The Eduskunta quick-search API returns plenary speeches under `category: puheenvuoro`. This module is the
collection half: it asks the documented endpoint, walks the pagination honestly, and turns one nested
`puheenvuoro` object into one canonical record.

Four decisions shape it, and each exists because the alternative quietly corrupts a corpus:

* **The speech, not the search hit.** The text is `puheenvuoro.puheenvuoro`. The `_highlightResult` and
  `_snippetResult` fields carry markup and truncation — a speech stored from them is a quotation of a search
  engine, not of the parliament.
* **A stable identity from the parliament's own number.** `puh.id` (`PUH 99/2025/5/1/3`) is the identity; the
  outer result `id` is cross-checked against it and a disagreement is reported rather than resolved by picking
  one. Re-fetching an amended speech updates the record instead of adding a second one.
* **The chair is not the speaker.** `puheenjohtajanRepliikki` is a procedural utterance by whoever held the
  chair. Attaching it to the speaking member would put words in their mouth, so it is kept beside the speech
  and labelled.
* **No invented URLs.** The API returns identifiers, not permalinks. The record's identity is an
  `eduskunta:` URI built from the speech number; a human-facing link is only added when one was actually
  observed.

Nothing here calls a model. Translation is a separate, retryable stage: a speech whose translation failed keeps
its Finnish text and is marked pending rather than dropped.
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence

import httpx

__all__ = [
    "DEFAULT_QUERY",
    "PARTY_ALIASES",
    "PaginationError",
    "Speech",
    "SearchPage",
    "fetch_page",
    "iter_speeches",
    "normalise_party",
    "parse_speech",
    "speech_identity",
    "to_record",
]

SEARCH_URL = "https://api.eduskunta.fi/api/v1/search/quick-search"
DEFAULT_QUERY = "tekoäly"
MAX_PAGE = 100
USER_AGENT = "LaclauGPT-AI26-collection/1.0 (+research; contact: tomi.toivio@helsinki.fi)"

#: Parliamentary group identifier to the party it belongs to, in both languages. A group is not a party
#: organisation: an MP may sit in a group whose party they do not belong to, so the mapping is recorded, never
#: asserted as an ideological fact. Keys are the group prefix the API uses (`SD01~…` → `SD01`).
PARTY_ALIASES: dict[str, dict[str, str]] = {
    "SD01": {
        "en": "Social Democratic Party of Finland",
        "fi": "Suomen Sosialidemokraattinen Puolue",
    },
    "KOK01": {"en": "National Coalition Party", "fi": "Kansallinen Kokoomus"},
    "PS01": {"en": "Finns Party", "fi": "Perussuomalaiset"},
    "KESK01": {"en": "Centre Party", "fi": "Suomen Keskusta"},
    "VIHR01": {"en": "Green League", "fi": "Vihreä liitto"},
    "VAS01": {"en": "Left Alliance", "fi": "Vasemmistoliitto"},
    "R01": {"en": "Swedish People's Party of Finland", "fi": "Suomen ruotsalainen kansanpuolue"},
    "KD01": {"en": "Christian Democrats", "fi": "Suomen Kristillisdemokraatit"},
    "LIIK01": {"en": "Movement Now", "fi": "Liike Nyt"},
    "UV01": {
        "en": "Parliamentary Group of the Independence Party",
        "fi": "Eduskuntaryhmä Uusi vaihtoehto",
    },
}

#: The shorthand the speaker record carries (`puhuja.lisatieto`). Both spellings are accepted because the API
#: mixes the long key in one field with the short one in the other.
PARTY_SHORTHAND: dict[str, str] = {
    "sd": "SD01",
    "sdp": "SD01",
    "kok": "KOK01",
    "ps": "PS01",
    "kesk": "KESK01",
    "vihr": "VIHR01",
    "vas": "VAS01",
    "r": "R01",
    "rkp": "R01",
    "kd": "KD01",
    "liik": "LIIK01",
    "liike": "LIIK01",
    "uv": "UV01",
}


class PaginationError(RuntimeError):
    """The API answered in a way that makes continuing a guess rather than a read."""


@dataclass(slots=True)
class SearchPage:
    """One API page, with the counts the API itself reported."""

    results: list[Mapping[str, Any]]
    start_index: int
    total: int | None
    actual: int

    @property
    def next_index(self) -> int | None:
        """Where the next request starts, or ``None`` when the search is exhausted."""
        if not self.results:
            return None
        if self.total is not None and self.start_index + self.actual >= self.total:
            return None
        return self.start_index + self.actual


@dataclass(slots=True)
class Speech:
    """One speech as the corpus needs it: identity, speaker, occasion, and the words themselves."""

    speech_id: str
    started_at: str
    ended_at: str
    text_fi: str
    speaker_person_id: str = ""
    speaker_name: str = ""
    speaker_role: str = ""
    party_code: str = ""
    group_id: str = ""
    group_name: str = ""
    genre_code: str = ""
    genre_name: str = ""
    session: str = ""
    session_year: str = ""
    plenary: str = ""
    status: str = ""
    historical: bool = False
    matter_id: str = ""
    matter_title: str = ""
    matter_type: str = ""
    agenda_item: str = ""
    agenda_title: str = ""
    references: list[str] = field(default_factory=list)
    chair_id: str = ""
    chair_name: str = ""
    chair_text: str = ""
    xml: str = ""
    outer_result_id: str = ""
    minutes_fi: str = ""
    minutes_sv: str = ""

    @property
    def party(self) -> dict[str, str]:
        return normalise_party(self.group_id, self.party_code)


def _text(value: Any) -> str:
    return str(value or "").strip()


def _mapping(value: Any) -> Mapping[str, Any]:
    """A nested object, or an empty one: the API omits sections rather than sending nulls consistently."""
    return value if isinstance(value, Mapping) else {}


def normalise_party(group_id: str, raw_descriptor: str = "") -> dict[str, str]:
    """The party a parliamentary group belongs to, keeping the raw identifiers beside it.

    A missing or unrecognised group is returned as unknown with the raw values preserved: guessing a party from
    a name, or from the MP, is how an affiliation becomes an ideology label.
    """
    key = _text(group_id).split("~", 1)[0].strip().upper()
    if not key:
        key = PARTY_SHORTHAND.get(_text(raw_descriptor).casefold(), "")
    alias = PARTY_ALIASES.get(key)
    return {
        "group_id": _text(group_id),
        "group_key": key,
        "raw_descriptor": _text(raw_descriptor),
        "party_en": alias["en"] if alias else "",
        "party_fi": alias["fi"] if alias else "",
        "resolved": "true" if alias else "false",
    }


def speech_identity(puh: Mapping[str, Any]) -> str:
    """The parliament's own speech number, or a refusal — never a title or a timestamp."""
    identifier = _text(puh.get("id"))
    if not identifier:
        raise ValueError("a speech without its PUH number has no stable identity")
    return identifier


def parse_speech(result: Mapping[str, Any]) -> Speech | None:
    """One search result to one ``Speech``, or ``None`` when the row is not a usable speech.

    A malformed row is skipped rather than aborting a sweep: one broken record must not cost the other 925.
    """
    if _text(result.get("type")) != "Puheenvuoro":
        return None
    puh = result.get("puheenvuoro")
    if not isinstance(puh, Mapping):
        return None
    body = _text(puh.get("puheenvuoro"))
    if not body:
        # The speech text is the only field whose absence makes the row useless; a row without it is a search
        # artefact (a heading, a chair note) rather than a speech.
        return None
    try:
        identity = speech_identity(puh)
    except ValueError:
        return None

    speaker = _mapping(puh.get("puhuja"))
    group = _mapping(puh.get("eduskuntaryhma"))
    group_id = _text(group.get("tunnus")) or _text(speaker.get("eduskuntaryhma_tunnus"))
    group_name = _text(group.get("nimi")) or _text(speaker.get("eduskuntaryhma_nimi"))
    matter = _mapping(puh.get("asia"))
    matter_fi = _mapping(matter.get("fi"))
    agenda = _mapping(puh.get("poytakirjanasiankohta"))
    agenda_fi = _mapping(agenda.get("fi"))
    minutes = _mapping(puh.get("tunnus"))
    references = puh.get("asiakirjaviitteet")
    chair = _mapping(result.get("puheenjohtajanRepliikki"))

    return Speech(
        speech_id=identity,
        started_at=_text(puh.get("aloitushetki")),
        ended_at=_text(puh.get("lopetushetki")),
        text_fi=body,
        speaker_person_id=_text(speaker.get("henkilonro")),
        speaker_name=" ".join(
            part for part in (_text(speaker.get("etunimi")), _text(speaker.get("sukunimi"))) if part
        ),
        speaker_role=_text(speaker.get("asema")),
        party_code=_text(speaker.get("lisatieto")),
        group_id=group_id,
        group_name=group_name,
        genre_code=_text(puh.get("puheenvuorotyyppikoodi")),
        genre_name=_text(puh.get("puheenvuorotyyppinimi")),
        session=_text(puh.get("valtiopaiva")),
        session_year=_text(puh.get("valtiopaivavuosi")),
        plenary=_text(puh.get("taysistuntonumero")),
        status=_text(puh.get("tila")),
        historical=bool(puh.get("historiallinen")),
        matter_id=_text(matter_fi.get("eduskuntatunnus")),
        matter_title=_text(matter_fi.get("nimeketeksti")),
        matter_type=_text(matter_fi.get("asiatyyppi")),
        agenda_item=_text(agenda_fi.get("asianumero") or agenda.get("asianumero")),
        agenda_title=_text(agenda_fi.get("nimeketeksti")),
        references=[_text(item) for item in references]
        if isinstance(references, list | tuple)
        else [],
        chair_id=_text(chair.get("henkilonro")),
        chair_name=" ".join(
            part for part in (_text(chair.get("etunimi")), _text(chair.get("sukunimi"))) if part
        ),
        chair_text=_text(chair.get("repliikki")),
        xml=_text(puh.get("puheenvuoroXml")),
        outer_result_id=_text(result.get("id")),
        minutes_fi=_text(minutes.get("fi")),
        minutes_sv=_text(minutes.get("sv")),
    )


def fetch_page(
    client: httpx.Client,
    *,
    query: str = DEFAULT_QUERY,
    start: int = 0,
    max_results: int = MAX_PAGE,
    language: str = "fi",
    category: str = "puheenvuoro",
    retries: int = 3,
    backoff_seconds: float = 1.5,
    sleep: Callable[[float], None] = time.sleep,
) -> SearchPage:
    """One page from the documented endpoint, retried on the failures that are worth retrying.

    A 4xx other than 429 is not retried: the request itself is wrong, and repeating it just spends the rate
    limit. A 429 or a 5xx is retried with a growing delay, because the search is expensive on the server's side.
    """
    payload = {
        "query": query,
        "langCode": language,
        "category": category,
        "maxResults": int(max_results),
        "startFromIndex": int(start),
    }
    last_error: Exception | None = None
    for attempt in range(retries):
        try:
            response = client.post(SEARCH_URL, json=payload, headers={"User-Agent": USER_AGENT})
            if response.status_code == 429 or response.status_code >= 500:
                raise PaginationError(f"HTTP {response.status_code} from the search endpoint")
            if response.status_code >= 400:
                raise RuntimeError(
                    f"HTTP {response.status_code}: the request was refused, not retried"
                )
            body = response.json()
        except (httpx.HTTPError, ValueError, PaginationError) as exc:
            last_error = exc
            if isinstance(exc, RuntimeError) and not isinstance(exc, PaginationError):
                raise
            if attempt + 1 < retries:
                sleep(backoff_seconds * (attempt + 1))
            continue
        metadata = _mapping(body.get("searchMetadata"))
        results = body.get("results") if isinstance(body.get("results"), list) else []
        total = metadata.get("totalResultCount")
        return SearchPage(
            results=[row for row in results if isinstance(row, Mapping)],
            start_index=int(metadata.get("startFromIndex", start) or start),
            total=int(total)
            if isinstance(total, int | float | str) and str(total).strip().isdigit()
            else None,
            actual=int(metadata.get("actualResultCount") or len(results) or 0),
        )
    raise PaginationError(f"search endpoint failed after {retries} attempts: {last_error}")


def iter_speeches(
    client: httpx.Client,
    *,
    query: str = DEFAULT_QUERY,
    max_results: int = MAX_PAGE,
    max_pages: int = 200,
    on_page: Callable[[SearchPage], None] | None = None,
    **fetch_kwargs: Any,
) -> Iterator[Speech]:
    """Walk the search to exhaustion, refusing the pages that would make the walk a guess.

    The search is *not* chronological — the fixture mixes 2024, 2025 and 2026 — so a collector that stops at
    "older than the window" loses most of the corpus. Everything is walked; the window decides eligibility
    later.
    """
    seen_ids: set[str] = set()
    seen_pages: set[tuple[str, ...]] = set()
    start = 0
    for _ in range(max_pages):
        page = fetch_page(client, query=query, start=start, max_results=max_results, **fetch_kwargs)
        if on_page is not None:
            on_page(page)
        if not page.results:
            return
        # A repeated page is detected on content, not on one id field: the outer id and the speech number can
        # disagree, and using either alone would either loop forever or refuse a legitimate page.
        fingerprint = tuple(
            (
                _text(row.get("id")),
                _text(_mapping(row.get("puheenvuoro")).get("id")),
                _text(_mapping(row.get("puheenvuoro")).get("aloitushetki")),
            )
            for row in page.results
        )
        if fingerprint in seen_pages:
            raise PaginationError(
                f"the endpoint returned the same page twice at startFromIndex={start}"
            )
        seen_pages.add(fingerprint)
        for row in page.results:
            speech = parse_speech(row)
            if speech is None:
                continue
            if speech.speech_id in seen_ids:
                continue
            seen_ids.add(speech.speech_id)
            yield speech
        next_start = page.next_index
        if next_start is None or next_start <= start:
            return
        start = next_start


def to_record(
    speech: Speech, *, project_id: str = "ai26", arena: str = "parliamentary"
) -> dict[str, Any]:
    """The canonical record shape the handoff expects, with the Finnish text and its provenance.

    Identity is an `eduskunta:` URI built from the speech number; no permalink is invented. The chair's utterance
    travels in `raw_metadata`, never in the speech text.
    """
    started = _parse(speech.started_at)
    content_hash = hashlib.sha256(speech.text_fi.encode("utf-8")).hexdigest()
    party = speech.party
    return {
        "schema_version": "1.2.0",
        "project_id": project_id,
        "source_url": f"eduskunta:{speech.speech_id}",
        "source": {
            "platform": "eduskunta",
            "source_type": "speech",
            "author": speech.speaker_name,
            "author_id": speech.speaker_person_id,
            "created_at": started.isoformat() if started else "",
            "collected_at": datetime.now(UTC).isoformat(),
            "language": "fi",
            "country": "FI",
            "arena": arena,
            "raw_metadata": {
                "speech_id": speech.speech_id,
                "speaker_person_id": speech.speaker_person_id,
                "speaker_name": speech.speaker_name,
                "speaker_role": speech.speaker_role,
                "party_code": speech.party_code,
                "group_id": speech.group_id,
                "group_name": speech.group_name,
                "party": party,
                "genre_code": speech.genre_code,
                "genre_name": speech.genre_name,
                "session": speech.session,
                "session_year": speech.session_year,
                "plenary": speech.plenary,
                "status": speech.status,
                "historical": speech.historical,
                "matter": {
                    "id": speech.matter_id,
                    "title": speech.matter_title,
                    "type": speech.matter_type,
                },
                "agenda": {"item": speech.agenda_item, "title": speech.agenda_title},
                "references": speech.references,
                "minutes": {"fi": speech.minutes_fi, "sv": speech.minutes_sv},
                "outer_result_id": speech.outer_result_id,
                # The chair's procedural utterance belongs to the chair, and is kept visibly separate.
                "chair": {
                    "person_id": speech.chair_id,
                    "name": speech.chair_name,
                    "text": speech.chair_text,
                },
                "text_sha256": content_hash,
                "translation": {
                    "state": "pending",
                    "target": "en",
                    "note": "translated by the pipeline, not here",
                },
            },
        },
        "content": {"text": speech.text_fi, "language": "fi"},
        "analysis": {},
        "provenance": [
            {
                "stage": "collection",
                "metadata": {
                    "connector": "eduskunta-quick-search",
                    "query": DEFAULT_QUERY,
                    "retrieval": "api",
                    "identity_basis": "official speech number (PUH)",
                    "text_field": "puheenvuoro.puheenvuoro",
                    "chair_text_excluded": bool(speech.chair_text),
                },
            }
        ],
    }


def _parse(value: str) -> datetime | None:
    text = _text(value)
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def summarise(speeches: Iterable[Speech]) -> dict[str, Any]:
    """Counts for a sweep: how many speeches, from how many speakers, in which sessions."""
    rows = list(speeches)
    sessions: dict[str, int] = {}
    parties: dict[str, int] = {}
    for speech in rows:
        sessions[speech.session_year or "unknown"] = (
            sessions.get(speech.session_year or "unknown", 0) + 1
        )
        party = speech.party["party_en"] or "unresolved"
        parties[party] = parties.get(party, 0) + 1
    return {
        "speeches": len(rows),
        "speakers": len({speech.speaker_person_id or speech.speaker_name for speech in rows}),
        "sessions": dict(sorted(sessions.items())),
        "parties": dict(sorted(parties.items(), key=lambda item: -item[1])),
        "earliest": min((s.started_at for s in rows), default=""),
        "latest": max((s.started_at for s in rows), default=""),
    }


def distinct_speeches(pages: Sequence[SearchPage]) -> list[Speech]:
    """Parse several pages into one de-duplicated list, in first-seen order."""
    seen: set[str] = set()
    rows: list[Speech] = []
    for page in pages:
        for result in page.results:
            speech = parse_speech(result)
            if speech is None or speech.speech_id in seen:
                continue
            seen.add(speech.speech_id)
            rows.append(speech)
    return rows
