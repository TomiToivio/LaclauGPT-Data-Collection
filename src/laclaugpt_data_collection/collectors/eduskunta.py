"""Public Finnish plenary speech search; one canonical record per speech."""
from __future__ import annotations

import hashlib
import json
import time
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import httpx

from ..models import (
    CanonicalRecord,
    CollectionProvenance,
    ContentSection,
    RawCaptureSection,
    SourceSection,
)

API = "https://api.eduskunta.fi/api/v1/search/quick-search"
PARTIES = {
    "kok": ("National Coalition Party", "Kansallinen Kokoomus"),
    "ps": ("Finns Party", "Perussuomalaiset"),
    "sd": ("Social Democratic Party of Finland", "Suomen Sosialidemokraattinen Puolue"),
    "kesk": ("Centre Party (Finland)", "Suomen Keskusta"),
    "vihr": ("Green League", "Vihreä liitto"),
    "vas": ("Left Alliance (Finland)", "Vasemmistoliitto"),
    "r": ("Swedish People's Party of Finland", "Ruotsalainen kansanpuolue"),
    "kd": ("Christian Democrats (Finland)", "Suomen Kristillisdemokraatit"),
    "liik": ("Movement Now", "Liike Nyt"),
}


def parse_speech(hit: dict[str, Any], query: str, captured_at: str) -> CanonicalRecord:
    """Preserve the exact Finnish source and keep procedural speech separate."""
    p = hit["puheenvuoro"]
    sid = p["id"]
    if not isinstance(sid, str) or not sid.startswith("PUH ") or hit.get("id") != sid:
        raise ValueError("speech ID mismatch")
    if hit.get("type") != "Puheenvuoro":
        raise ValueError("not a speech")
    original = p["puheenvuoro"]
    if not isinstance(original, str) or not original.strip():
        raise ValueError("missing original speech")
    start = datetime.fromisoformat(p["aloitushetki"])
    if start.tzinfo is None:
        raise ValueError("missing speech timezone")
    speaker = p.get("puhuja") or {}
    person = str(speaker.get("henkilonro") or "")
    name = " ".join(str(speaker.get(k) or "").strip() for k in ("etunimi", "sukunimi")).strip()
    abbreviation = str(speaker.get("lisatieto") or "").strip().casefold()
    party = PARTIES.get(abbreviation)
    group = str(speaker.get("eduskuntaryhma_tunnus") or "")
    matter = (p.get("asia") or {}).get("fi") or {}
    agenda = (p.get("poytakirjanasiankohta") or {}).get("fi") or {}
    checksum = hashlib.sha256(json.dumps(p, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    metadata = {
        "speech_id": sid, "speaker_id": f"FI-Eduskunta:{person}" if person else None,
        "speaker_name": name, "speaker_role": speaker.get("asema"),
        "party_abbreviation": abbreviation, "parliamentary_group": group,
        "party_name_en": party[0] if party else None, "party_name_fi": party[1] if party else None,
        "party_attribution": "speech_api_descriptor_unverified_membership" if party else "unknown",
        "party_context_urls": [
            "https://en.wikipedia.org/wiki/" + quote(party[0].replace(" ", "_")),
            "https://fi.wikipedia.org/wiki/" + quote(party[1].replace(" ", "_")),
        ] if party else [],
        "speech_end": p.get("lopetushetki"), "local_clock": p.get("kellonaika"),
        "minutes": p.get("tunnus"), "approval_status": p.get("tila"),
        "historical": p.get("historiallinen"), "speech_genre_code": p.get("puheenvuorotyyppikoodi"),
        "speech_genre": p.get("puheenvuorotyyppinimi"), "session": p.get("valtiopaiva"),
        "session_year": p.get("valtiopaivavuosi"), "plenary_number": p.get("taysistuntonumero"),
        "matter": p.get("asia"), "agenda": p.get("poytakirjanasiankohta"),
        "matter_id": matter.get("eduskuntatunnus"), "agenda_item": agenda.get("kohtanumero"),
        "agenda_id": f"{agenda.get('eduskuntatunnus')}:{agenda.get('kohtanumero')}"
        if agenda.get("eduskuntatunnus") and agenda.get("kohtanumero") else None,
        "document_references": p.get("asiakirjaviitteet"),
        "chair_procedural_turn": p.get("puheenjohtajanRepliikki"),
        "api_url": API, "search_query": query, "keyword_selected": True,
        "transcript_permalink_status": "unresolved", "translation_status": "pending",
        "translation_source_language": "fi", "translation_target_language": "en",
        "debate_context_status": "keyword_search_only", "explicit_reply_target": None,
        "content_sha256": hashlib.sha256(original.encode()).hexdigest(),
        "speech_revision": checksum,
    }
    record = CanonicalRecord(
        source_url="urn:fi:eduskunta:speech:" + quote(sid, safe=""),
        source_native_ids={"document_id": sid},
        source=SourceSection(platform="eduskunta", source_type="PARLIAMENTARY_SPEECH",
                             author=name, author_fullname=name, country="FI", language="fi",
                             created_at=start.astimezone(UTC).isoformat(), collected_at=captured_at,
                             collector="eduskunta-quick-search", collection_method="api",
                             raw_metadata=metadata),
        content=ContentSection(text=original, language="fi", title=matter.get("nimeketeksti")),
        raw_capture=RawCaptureSection(payload=p, checksum=checksum, content_type="application/json",
                                      captured_at=captured_at, metadata={"api_url": API}),
        provenance=[CollectionProvenance(module="eduskunta-quick-search", method="POST",
                                         api_url=API, visited_url=API, captured_at=captured_at,
                                         metadata={"query": query, "speech_id": sid})],
    )
    record.refresh_human_readable()
    return record


def scan(query: str = "tekoäly", *, page_size: int = 20, max_pages: int = 100,
         transport: httpx.BaseTransport | None = None, sleep=time.sleep
         ) -> tuple[list[CanonicalRecord], list[str]]:
    """Page by actual result count, never by date or search rank."""
    if not query.strip() or not 1 <= page_size <= 20 or not 1 <= max_pages <= 500:
        raise ValueError("invalid bounded speech search")
    records: dict[str, CanonicalRecord] = {}
    warnings: list[str] = []
    offset = 0
    total = None
    seen_pages: set[tuple[str, ...]] = set()
    with httpx.Client(timeout=30, transport=transport) as client:
        for _ in range(max_pages):
            for attempt in range(3):
                try:
                    response = client.post(API, json={"query": query, "langCode": "fi",
                        "category": "puheenvuoro", "maxResults": page_size, "startFromIndex": offset})
                    response.raise_for_status()
                    break
                except (httpx.TimeoutException, httpx.NetworkError, httpx.HTTPStatusError) as exc:
                    if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code not in {429, 500, 502, 503, 504}:
                        raise
                    if attempt == 2:
                        raise
                    sleep(2 ** attempt)
            payload = response.json()
            meta, hits = payload["searchMetadata"], payload["results"]
            actual, reported = meta["actualResultCount"], meta["totalResultCount"]
            if not isinstance(hits, list) or actual != len(hits) or meta["startFromIndex"] != offset:
                warnings.append("eduskunta: invalid page count/index; incomplete scan")
                break
            if total is not None and reported != total:
                warnings.append("eduskunta: changing search total; possible incomplete scan")
            total = reported
            if not hits:
                if offset < reported:
                    warnings.append("eduskunta: empty page before reported total")
                break
            page_ids = tuple(str(h.get("id")) if isinstance(h, dict) else "" for h in hits)
            if page_ids in seen_pages:
                warnings.append("eduskunta: repeated page; incomplete scan")
                break
            seen_pages.add(page_ids)
            stamp = datetime.now(UTC).isoformat()
            for hit in hits:
                try:
                    record = parse_speech(hit, query, stamp)
                except (KeyError, TypeError, ValueError, AttributeError):
                    warnings.append("eduskunta: malformed speech skipped")
                    continue
                records[record.source_url] = record
            offset += actual
            if offset >= reported:
                break
            sleep(0.25)
        else:
            warnings.append("eduskunta: page limit reached; incomplete scan")
    if total is not None and len(records) != total:
        warnings.append(f"eduskunta: unique={len(records)} reported={total}; coverage not exhaustive")
    ordered = sorted(records.values(), key=lambda r: (r.source.created_at or "", r.source_url))
    groups: dict[str, list[CanonicalRecord]] = {}
    for record in ordered:
        agenda = record.source.raw_metadata["agenda_id"]
        if agenda:
            groups.setdefault(agenda, []).append(record)
    for group in groups.values():
        for i, record in enumerate(group):
            record.source.raw_metadata["keyword_matched_neighbours"] = [
                {"speech_id": other.source_native_ids["document_id"],
                 "speaker": other.source.author, "speech_start": other.source.created_at}
                for other in group[max(0, i-2):i+3] if other is not record
            ]
    return list(reversed(ordered)), warnings


def translate(record: CanonicalRecord) -> bool:
    """Use the existing translation adapter, retaining original Finnish on failure."""
    from .news_fi_sv import translate_markdown

    result = translate_markdown(record.content.text, source_language="fi")
    metadata = record.source.raw_metadata
    metadata["translation_status"] = "ok" if result.get("status") == "ok" and result.get("text") else "pending"
    metadata["translation_backend"] = result.get("backend")
    metadata["translation_attempt_status"] = result.get("status")
    if metadata["translation_status"] != "ok":
        return False
    record.content.translated_text = result["text"]
    record.provenance.append(CollectionProvenance(
        stage="translation", module="eduskunta", method=str(result.get("backend") or ""),
        metadata={"source_language": "fi", "target_language": "en", "model_version": "not_reported"},
    ))
    return True
