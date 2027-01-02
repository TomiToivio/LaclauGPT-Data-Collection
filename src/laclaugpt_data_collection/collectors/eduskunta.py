"""Finnish Parliament keyword-selected speech collector (#558)."""
from __future__ import annotations

import hashlib
import json
import time
from datetime import UTC, datetime
from typing import Any
from collections.abc import Callable
from urllib.parse import quote

import httpx

from ..models import CanonicalRecord, CollectionProvenance, NormalizedRecord
from ..realtime import RealtimePolicy, parse_source_time
from .base import CollectionResult

ENDPOINT = "https://api.eduskunta.fi/api/v1/search/quick-search"
PARTIES = {
    "ps": ("Finns Party", "Perussuomalaiset"),
    "kok": ("National Coalition Party", "Kansallinen Kokoomus"),
    "sd": ("Social Democratic Party of Finland", "Suomen Sosialidemokraattinen Puolue"),
    "sdp": ("Social Democratic Party of Finland", "Suomen Sosialidemokraattinen Puolue"),
    "kesk": ("Centre Party (Finland)", "Suomen Keskusta"),
    "vihr": ("Green League", "Vihreä liitto"),
    "vas": ("Left Alliance (Finland)", "Vasemmistoliitto"),
    "r": ("Swedish People's Party of Finland", "Suomen ruotsalainen kansanpuolue"),
    "kd": ("Christian Democrats (Finland)", "Suomen Kristillisdemokraatit"),
    "liik": ("Movement Now", "Liike Nyt"),
}


def speech_record(item: dict[str, Any], query: str) -> NormalizedRecord:
    """Map the unmodified speech, never highlights or the chair's utterance."""
    speech = item.get("puheenvuoro")
    if item.get("type") != "Puheenvuoro" or not isinstance(speech, dict):
        raise ValueError("type/puheenvuoro: not a speech")
    identity = str(speech.get("id") or "").strip()
    body = speech.get("puheenvuoro")
    if not identity.startswith("PUH ") or not isinstance(body, str) or not body.strip():
        raise ValueError("puheenvuoro.id: invalid identity" if not identity.startswith("PUH ") else "puheenvuoro.puheenvuoro: missing speech text")
    outer_id = item.get("id")
    if outer_id and str(outer_id) != identity:
        raise ValueError("id/puheenvuoro.id: identity mismatch")
    speaker = speech.get("puhuja") or {}
    person = str(speaker.get("henkilonro") or "")
    name = " ".join(str(speaker.get(key) or "").strip() for key in ("etunimi", "sukunimi")).strip()
    published = parse_source_time(speech.get("aloitushetki"))
    # Issue #741: a speech without a start time is still a speech. The quick-search index returns
    # the 2009 session with `aloitushetki: null` on most items, and refusing those discarded the
    # text, the speaker and the identity because one field was empty. The date is never invented:
    # the record is stored with no publication time, the provenance says where the date would have
    # come from (`aloitushetki` / `valtiopaivavuosi` / `missing`), and `analysis_eligibility`
    # declines it explicitly with `missing_source_publication_time`.
    date_source = "aloitushetki" if published is not None else ""
    session_year = str(speech.get("valtiopaivavuosi") or "").strip()
    if published is None and session_year.isdigit() and len(session_year) == 4:
        date_source = "valtiopaivavuosi"
    if published is None and not date_source:
        date_source = "missing"
    stamp = datetime.now(UTC).isoformat()
    # This is explicitly a semantic URI, not an invented official permalink.
    url = "urn:fi:eduskunta:speech:" + quote(identity, safe="")
    revision = hashlib.sha256(json.dumps(speech, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    record = NormalizedRecord(
        document_id=identity, platform="web", source_url=url, text=body,
        author=name, language="fi",
        # #779: the route is observed here (HTTP API query), never guessed.
        collection_method="http",
        timestamp=published.isoformat() if published is not None else "",
        collected_at=stamp, raw_payload=item, raw_content_type="application/json",
        collection_provenance=CollectionProvenance(
            module="eduskunta-quick-search", visited_url=ENDPOINT, api_url=ENDPOINT,
            transformations=["nested-speech-map"],
            metadata={
                "query": query,
                "speech_id": identity,
                "revision": revision,
                # Say where the date came from, so a record without one is a stated fact.
                "date_source": date_source,
                "valtiopaivavuosi": session_year or None,
            },
        ),
    )
    record.source.source_type = "parliamentary_speech"
    record.source.country = "FI"
    record.source_native_ids["speech_id"] = identity
    record.source_native_ids["person_id"] = person
    matter = speech.get("asia") or {}
    matter_fi = matter.get("fi") or {}
    record.content.title = str(matter_fi.get("nimeketeksti") or identity)
    alias = str(speaker.get("lisatieto") or "").strip().casefold()
    party = PARTIES.get(alias)
    metadata = record.source.raw_metadata
    metadata.update({
        "speech_id": identity, "speaker_id": f"FI-Eduskunta:{person}" if person else None,
        "speaker_name": name, "speaker_role": speaker.get("asema"),
        "party_descriptor": speaker.get("lisatieto"),
        "parliamentary_group": speaker.get("eduskuntaryhma_tunnus"),
        "party_candidate": {"english": party[0], "finnish": party[1],
                            "en_wikipedia": "https://en.wikipedia.org/wiki/" + quote(party[0].replace(" ", "_")),
                            "fi_wikipedia": "https://fi.wikipedia.org/wiki/" + quote(party[1].replace(" ", "_")),
                            "status": "speech_descriptor_unverified"} if party else None,
        "speech_end": speech.get("lopetushetki"), "display_clock": speech.get("kellonaika"),
        "minutes": speech.get("tunnus"), "approval_status": speech.get("tila"),
        "historical": speech.get("historiallinen"), "genre_code": speech.get("puheenvuorotyyppikoodi"),
        "genre": speech.get("puheenvuorotyyppinimi"),
        "session": speech.get("valtiopaiva"), "session_year": speech.get("valtiopaivavuosi"),
        "plenary_number": speech.get("taysistuntonumero"), "matter": matter,
        "agenda": speech.get("poytakirjanasiankohta"), "document_references": speech.get("asiakirjaviitteet"),
        "chair_utterance": speech.get("puheenjohtajanRepliikki") or item.get("puheenjohtajanRepliikki"),
        "explicit_reply_target": None,
        "keyword_selected": True,
        "official_permalink": None, "api_url": ENDPOINT, "query": query,
        "content_revision": revision, "text_completeness": "full_text",
        "translation_status": "pending", "debate_context_status": "keyword_matches_only",
    })
    return record


def _request(client: httpx.Client, payload: dict[str, Any]) -> dict[str, Any]:
    for attempt in range(3):
        try:
            response = client.post(ENDPOINT, json=payload)
            response.raise_for_status()
            value = response.json()
            if not isinstance(value, dict):
                raise ValueError("non-object response")
            return value
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code not in {429, 500, 502, 503, 504}:
                raise
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)
    raise AssertionError("unreachable")


def _identity(item: Any) -> str:
    """The raw item's identity, for telling a repeated page from an unparseable one."""
    if isinstance(item, dict) and isinstance(item.get("puheenvuoro"), dict):
        return str(item["puheenvuoro"].get("id") or "")
    return str(item.get("id") or "") if isinstance(item, dict) else ""


def scan_speeches(
    fetch: Callable[[dict[str, Any]], dict[str, Any]], *, query: str = "tekoäly",
    max_pages: int = 100, page_size: int = 20, max_empty_pages: int = 5,
) -> CollectionResult:
    """Scan relevance-ranked speech search, tolerating pages that cannot be parsed.

    The search API returns relevance-ranked results, and `aloitushetki` is null on a large share of
    them; those items are correctly refused, but a page consisting mostly of them yields no *new*
    records even though it is not a repeat. Ending the scan there conflated "the server repeated a
    page" with "nothing on this page could be parsed", and collapsed a 2 853-item search to its first
    page (#741). The two events are now distinguished: an identical page ends the scan, an
    unproductive one is counted and tolerated up to a bound.
    """
    if not query.strip() or not 1 <= page_size <= 20 or not 1 <= max_pages <= 500:
        raise ValueError("invalid bounded speech search")
    if not 1 <= max_empty_pages <= 50:
        raise ValueError("invalid empty-page tolerance")
    result = CollectionResult()
    rejected = 0
    previous_total = None
    previous_page: list[str] | None = None
    empty_pages = 0
    seen: set[str] = set()
    offset = 0
    for _ in range(max_pages):
        payload = {"query": query, "langCode": "fi", "category": "puheenvuoro",
                   "maxResults": page_size, "startFromIndex": offset}
        result.requests_seen += 1
        response = fetch(payload)
        items = response.get("results")
        metadata = response.get("searchMetadata")
        if not isinstance(items, list) or not isinstance(metadata, dict):
            raise ValueError("malformed search response")
        actual = metadata.get("actualResultCount")
        total = metadata.get("totalResultCount")
        start = metadata.get("startFromIndex", offset)
        if not isinstance(actual, int) or actual != len(items) or start != offset:
            raise ValueError("inconsistent pagination metadata")
        result.bodies_seen += 1
        result.raw_items_seen += actual
        if previous_total is not None and total != previous_total:
            result.warnings.append("eduskunta changing search total; possible incomplete scan")
        previous_total = total
        if not items:
            if isinstance(total, int) and offset < total:
                result.warnings.append("eduskunta empty page before reported total")
            break
        new = 0
        page_ids = [_identity(item) for item in items]
        for item in items:
            try:
                record = speech_record(item, query)
            except (ValueError, TypeError, AttributeError) as exc:
                rejected += 1
                identity = _identity(item) or "<unavailable>"
                result.warnings.append(
                    f"eduskunta malformed speech id={identity[:100]!r} "
                    f"field/error={str(exc)[:160]} ({type(exc).__name__})"
                )
                continue
            if record.source_url not in seen:
                seen.add(record.source_url)
                result.records.append(record)
                new += 1
        if items and page_ids == previous_page:
            result.warnings.append("eduskunta repeated page; scan incomplete")
            break
        previous_page = page_ids
        if not new:
            # Unproductive but not repeated: a tolerance, because refusing to continue would turn a
            # shared API weakness into a silent end of collection (#741).
            empty_pages += 1
            if empty_pages >= max_empty_pages:
                result.warnings.append(
                    f"eduskunta {empty_pages} consecutive unproductive pages "
                    f"(no new speech); scan incomplete")
                break
        else:
            empty_pages = 0
        offset += actual
        if isinstance(total, int) and offset >= total:
            break
        time.sleep(0.1)
    else:
        result.warnings.append("eduskunta page cap reached; scan may be incomplete")
    if rejected:
        result.warnings.append(f"eduskunta malformed_speeches_dropped={rejected}")
    if isinstance(previous_total, int) and len(seen) != previous_total:
        result.warnings.append(f"eduskunta unique={len(seen)} reported={previous_total}; coverage not exhaustive")
    return result


def collect_speeches(*, query: str, limit: int, max_pages: int = 100,
                     already_collected: Callable[[NormalizedRecord], bool] = lambda _: False,
                     pending: list[CanonicalRecord] | None = None) -> CollectionResult:
    from .news import translate

    pending = pending or []
    try:
        with httpx.Client(timeout=30, follow_redirects=False, trust_env=False) as client:
            result = scan_speeches(lambda payload: _request(client, payload), query=query, max_pages=max_pages)
    except (httpx.HTTPError, ValueError):
        if not pending:
            raise
        result = CollectionResult(warnings=["eduskunta API scan failed; retrying stored translations"])

    floor = RealtimePolicy.ai26().publication_date_floor
    all_records = result.records
    matching = []
    for record in all_records:
        meta = record.source.raw_metadata
        agenda = meta["agenda"]
        if agenda:
            peers = [r for r in all_records if r.source_url != record.source_url
                     and r.source.raw_metadata["agenda"] == agenda
                     and r.source.raw_metadata["minutes"] == meta["minutes"]]
            meta["keyword_matched_context"] = [
                {"speech_id": p.source_native_ids["speech_id"], "speaker": p.source.author,
                 "start": p.source.created_at, "source_url": p.source_url}
                for p in sorted(peers, key=lambda p: p.source.created_at or "")[:20]
            ]
        published = parse_source_time(record.source.created_at)
        if floor and published and published < floor:
            continue
        if not already_collected(record):
            matching.append(record)
    result.warnings.append(f"eduskunta scanned={len(all_records)} eligible_new={len(matching)}; older speeches excluded")
    latest = {r.source_url: r for r in matching}
    # Reuse the latest scanned revision if present; never overwrite it with an older pending one.
    candidates = [latest.pop(r.source_url, r) for r in pending]
    candidates += sorted(latest.values(), key=lambda r: r.source.created_at or "", reverse=True)
    result.records = [NormalizedRecord.model_validate(r.model_dump()) for r in candidates[:limit]]
    for record in result.records:
        try:
            record.content.translated_text = translate(record.content.text, "fi")
            record.intermediate.translations.append({"language": "en", "source_language": "fi",
                                                     "backend": "google/deep-translator"})
            record.source.raw_metadata["translation_status"] = "complete"
            record.provenance.append(CollectionProvenance(
                stage="translation", module="eduskunta", method="google/deep-translator",
                metadata={"source_language": "fi", "target_language": "en",
                          "model_version": "not_reported"},
            ))
        except Exception:
            result.warnings.append("eduskunta translation pending")
    return result
