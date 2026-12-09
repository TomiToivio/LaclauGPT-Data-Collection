"""AI Incident Database (AIID) snapshot collector (#AIID).

The AIID is a curated database of *reported* AI harms: 1,869 incidents grouping 7,583 publisher reports,
with a CSET taxonomy of classifications. For this project it is not a news source — it is a structured,
dated record of **claims that an AI system caused harm**, which is exactly the kind of object a discourse
analysis of AI can treat.

Three properties drove the design.

**The API is not for us.** ``incidentdatabase.ai/api/graphql`` answers ``403 Forbidden - Invalid origin`` for
any client outside their own domains; the allowlist is deliberate (``requestOrigin.ts``). Spoofing the
``Origin`` header would be circumventing an access control, so this collector does not use the API at all.

**The snapshot is.** They publish weekly point-in-time dumps (JSON, MongoDB archive, CSV) of the full
database on a public bucket, linked from ``/research/snapshots/``. A dated dump is a better source than a
scrape on every axis that matters here: reproducible, complete, and versioned — a citation can name the
snapshot instead of the day we happened to crawl.

**Nothing here is a fact about the world.** An AIID incident is an editor's summary of reports, and its
"alleged deployer" field is an allegation by someone. Both are recorded as such, in dedicated fields, so a
downstream claim cannot quietly upgrade an allegation into a finding.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Iterator, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..models import CollectionProvenance, NormalizedRecord

#: The page that lists these dumps, quoted in provenance so a reader can find the next one.
SNAPSHOT_INDEX_URL = "https://incidentdatabase.ai/research/snapshots/"
SNAPSHOT_FILENAME = re.compile(r"backup-(\d{8,14})\.tar\.bz2$")

#: Fields on an incident that describe what the AIID *editor* wrote, not what a court found.
_EDITOR_SUMMARY = "aiid_editor_summary"
#: Fields that carry somebody's allegation.
_ALLEGED = "alleged"


def snapshot_id_from_path(path: str | Path) -> str:
    """``backup-20261207100658.tar.bz2`` → ``20261207100658``.

    The dump's own timestamp, so records stay attributed to a snapshot even after the tarball is deleted.
    """
    name = Path(path).name
    match = SNAPSHOT_FILENAME.search(name)
    if not match:
        raise ValueError(
            f"{name!r} is not an AIID snapshot filename (expected backup-<timestamp>.tar.bz2)"
        )
    return match.group(1)


def _sha256(path: Path, *, chunk: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(chunk):
            digest.update(block)
    return digest.hexdigest()


def iter_docs(path: str | Path) -> Iterator[Mapping[str, Any]]:
    """Stream a ``mongodump`` BSON file without loading it into memory."""
    from bson import decode_file_iter

    with Path(path).open("rb") as handle:
        yield from decode_file_iter(handle)


def snapshot_manifest(snapshot_dir: str | Path, *, hash_files: bool = True) -> dict[str, Any]:
    """Counts and hashes of one extracted snapshot, so a corpus can name what it was built from."""
    root = Path(snapshot_dir)
    product = root / "aiidprod" if (root / "aiidprod").is_dir() else root
    manifest: dict[str, Any] = {
        "snapshot_dir": str(product),
        "index_url": SNAPSHOT_INDEX_URL,
        "collections": {},
    }
    for bson in sorted(product.glob("*.bson")):
        entry: dict[str, Any] = {"bytes": bson.stat().st_size}
        if hash_files:
            entry["sha256"] = _sha256(bson)
        entry["documents"] = sum(1 for _ in iter_docs(bson))
        manifest["collections"][bson.stem] = entry
    return manifest


def _published(value: Any) -> str:
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat()
    text = str(value or "").strip()
    return text


#: Fields that are large and are not needed to identify or analyse a document. The vector embeddings in
#: particular are model output, not source data, and would multiply the corpus size for no analytic gain.
_HEAVY_FIELDS = ("embedding", "tsne")


def _jsonable(value: Any) -> Any:
    """Make a BSON value JSON-safe without losing it.

    An ObjectId appears not only as ``_id`` but inside arrays such as ``editors``, so a key-level rule is not
    enough: the conversion has to walk the document. Datetimes become ISO strings; anything else exotic becomes
    its string form rather than raising at write time, because a corpus write failing halfway is worse than a
    field that is a string where a reader might have hoped for a type.
    """
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat()
    if type(value).__name__ == "ObjectId":
        return str(value)
    return value


def _payload(doc: Mapping[str, Any], *, include_text: bool) -> dict[str, Any]:
    """A raw payload that cannot smuggle in what the record decided not to store.

    Dropping ``plain_text`` when ``include_text`` is false is the point: a "metadata-only" record whose raw
    payload still contains the publisher's full article is metadata-only in name.
    """
    keep: dict[str, Any] = {}
    for key, value in doc.items():
        if key in _HEAVY_FIELDS:
            continue
        if key == "plain_text" and not include_text:
            continue
        if key == "_id":
            # Mongo's ObjectId is not JSON-serialisable; its string form is what a reader can act on.
            keep["mongo_id"] = str(value)
            continue
        keep[key] = _jsonable(value)
    return keep


def _as_list(value: Any) -> list[Any]:
    """The dump mixes real lists with JSON-encoded strings, sometimes within one collection.

    ``authors`` is a list in some documents and the string ``"[]"`` in others; ``reports`` likewise. Coercing
    with ``list(value)`` on a string would produce characters, so every sequence field goes through this.
    """
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, tuple):
        return list(value)
    text = str(value).strip()
    if not text:
        return []
    if text.startswith("["):
        import json

        try:
            parsed = json.loads(text)
            return parsed if isinstance(parsed, list) else []
        except json.JSONDecodeError:
            return []
    return [part.strip() for part in text.split(",") if part.strip()]


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().casefold() in {"true", "1", "yes", "y"}


def _document_text(doc: Mapping[str, Any]) -> str:
    """``plain_text`` in newer reports, ``text`` in older and unreviewed ones. Both are the publisher's copy."""
    return _text_or_empty(doc.get("plain_text")) or _text_or_empty(doc.get("text"))


def _text_or_empty(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def incident_record(
    doc: Mapping[str, Any], *, snapshot_id: str, include_editor_notes: bool = True
) -> NormalizedRecord:
    """One incident as a record whose text is explicitly an AIID editor summary.

    ``reports`` is kept as the incident's membership list: it is the edge set that makes an incident a cluster
    of sources rather than a single article, and losing it would make the grouping unrecoverable.
    """
    incident_id = str(doc.get("incident_id") or "").strip()
    if not incident_id:
        raise ValueError("incident without incident_id")
    title = _text_or_empty(doc.get("title"))
    description = _text_or_empty(doc.get("description"))
    if not (title or description):
        raise ValueError(f"incident {incident_id}: no title and no description")

    body = "\n\n".join(part for part in (title, description) if part)
    notes = _text_or_empty(doc.get("editor_notes")) if include_editor_notes else ""
    stamp = datetime.now(UTC).isoformat()
    url = f"https://incidentdatabase.ai/cite/{incident_id}/"

    record = NormalizedRecord(
        document_id=f"aiid-incident-{incident_id}",
        source_url=url,
        platform="web",
        text=body,
        author="AI Incident Database editors",
        language="en",
        timestamp=_published(doc.get("date")),
        collected_at=stamp,
        raw_payload=_payload(doc, include_text=True),
        raw_content_type="application/bson",
        collection_provenance=CollectionProvenance(
            module="aiid-snapshot",
            visited_url=SNAPSHOT_INDEX_URL,
            api_url="",
            transformations=["mongodump-bson", "incident-summary"],
            metadata={"aiid_snapshot": snapshot_id, "incident_id": incident_id},
        ),
    )
    record.source.source_type = "ai_incident_summary"
    report_numbers = [int(n) for n in _as_list(doc.get("reports")) if str(n).isdigit()]
    record.source_native_ids["incident_id"] = incident_id
    # The native-id map is string-valued; the membership list also lives in raw_metadata, where a list is legal.
    record.source_native_ids["report_numbers"] = ",".join(str(n) for n in report_numbers)
    metadata = record.source.raw_metadata
    metadata.update(
        {
            "aiid_snapshot": snapshot_id,
            "aiid_snapshot_index": SNAPSHOT_INDEX_URL,
            "incident_id": incident_id,
            # The epistemic status of every prose field below: an editor's summary, not a finding.
            "text_source": _EDITOR_SUMMARY,
            "editor_notes": notes,
            "editor_notes_status": _EDITOR_SUMMARY,
            "report_numbers": report_numbers,
            "alleged_deployer": _as_list(doc.get("Alleged deployer of AI system")),
            "alleged_developer": _as_list(doc.get("Alleged developer of AI system")),
            "alleged_harmed_parties": _as_list(doc.get("Alleged harmed or nearly harmed parties")),
            "attribution_status": _ALLEGED,
            "editor_similar_incidents": _as_list(doc.get("editor_similar_incidents")),
            "editor_dissimilar_incidents": _as_list(doc.get("editor_dissimilar_incidents")),
            "nlp_similar_incidents": _as_list(doc.get("nlp_similar_incidents")),
            "implicated_systems": _as_list(doc.get("implicated_systems")),
            "text_completeness": "editor_summary",
        }
    )
    return record


def report_record(
    doc: Mapping[str, Any],
    *,
    snapshot_id: str,
    incident_ids: Iterable[str] = (),
    include_text: bool = False,
) -> NormalizedRecord:
    """One publisher report. Text is third-party and is **not** stored unless asked for.

    The default is metadata-only on purpose. A report's ``plain_text`` belongs to the publisher
    (NYT, Yle, a security vendor's blog), not to the Responsible AI Collaborative and not to us; storing it is
    a per-publisher decision that this collector should not make silently. ``include_text=True`` stores it with
    ``text_licence="publisher"`` so the decision is visible in the record.
    """
    number = doc.get("report_number")
    if number is None:
        raise ValueError("report without report_number")
    report_number = int(number)
    url = _text_or_empty(doc.get("url"))
    title = _text_or_empty(doc.get("title"))
    article = _document_text(doc)
    if not (url or title or article):
        raise ValueError(f"report {report_number}: no url, title or text")

    author = ", ".join(str(a) for a in _as_list(doc.get("authors")))
    stored_text = article if include_text else ""
    # A report with neither a title nor a url still exists in the database; its identity is its report number,
    # and the AIID page for that number is the honest locator rather than an invented publisher link.
    body = stored_text or title or article[:200]
    stamp = datetime.now(UTC).isoformat()

    record = NormalizedRecord(
        document_id=f"aiid-report-{report_number}",
        source_url=url or f"https://incidentdatabase.ai/reports/{report_number}/",
        platform="web",
        text=body,
        author=author,
        language=_text_or_empty(doc.get("language")) or "en",
        timestamp=_published(doc.get("date_published")),
        collected_at=stamp,
        raw_payload=_payload(doc, include_text=include_text),
        raw_content_type="application/bson",
        collection_provenance=CollectionProvenance(
            module="aiid-snapshot",
            visited_url=url or SNAPSHOT_INDEX_URL,
            api_url="",
            transformations=["mongodump-bson"],
            metadata={"aiid_snapshot": snapshot_id, "report_number": report_number},
        ),
    )
    record.source.source_type = "ai_incident_report"
    record.source_native_ids["report_number"] = str(report_number)
    record.source_native_ids["incident_ids"] = ",".join(str(i) for i in incident_ids)
    metadata = record.source.raw_metadata
    metadata.update(
        {
            "aiid_snapshot": snapshot_id,
            "aiid_snapshot_index": SNAPSHOT_INDEX_URL,
            "report_number": report_number,
            "source_domain": _text_or_empty(doc.get("source_domain")),
            "publisher_title": title,
            "description": _text_or_empty(doc.get("description")),
            "is_incident_report": _as_bool(doc.get("is_incident_report")),
            # Whose words these are: the publisher's article, quoted by the AIID, not the AIID's own prose.
            "text_source": "publisher_article" if stored_text else "publisher_title_only",
            "text_licence": "publisher" if stored_text else "not_stored",
            "text_completeness": "full_text" if stored_text else "metadata_only",
            "date_published": _published(doc.get("date_published")),
        }
    )
    return record


def _incident_membership(incidents: Iterable[Mapping[str, Any]]) -> dict[int, list[str]]:
    """report_number → incident ids, from the incidents' own ``reports`` arrays."""
    mapping: dict[int, list[str]] = {}
    for incident in incidents:
        incident_id = str(incident.get("incident_id") or "")
        for number in _as_list(incident.get("reports")):
            try:
                mapping.setdefault(int(number), []).append(incident_id)
            except (TypeError, ValueError):
                continue
    return mapping


def load_snapshot(
    snapshot_dir: str | Path,
    *,
    snapshot_id: str = "",
    include_text: bool = False,
    limit: int | None = None,
    kinds: tuple[str, ...] = ("incident", "report"),
) -> dict[str, Any]:
    """Read one extracted snapshot into records. Deterministic: incidents by numeric id, reports by number."""
    root = Path(snapshot_dir)
    product = root / "aiidprod" if (root / "aiidprod").is_dir() else root
    if not snapshot_id:
        raise ValueError("snapshot_id is required: a record must name the dump it came from")

    incidents = (
        list(iter_docs(product / "incidents.bson")) if (product / "incidents.bson").exists() else []
    )
    incidents.sort(key=lambda d: int(d.get("incident_id") or 0))
    membership = _incident_membership(incidents)

    records: list[NormalizedRecord] = []
    warnings: list[str] = []
    if "incident" in kinds:
        for doc in incidents[: limit or len(incidents)]:
            try:
                records.append(incident_record(doc, snapshot_id=snapshot_id))
            except ValueError as exc:  # a malformed incident is reported, never silently skipped
                warnings.append(f"incident skipped: {exc}")

    if "report" in kinds:
        reports = (
            list(iter_docs(product / "reports.bson")) if (product / "reports.bson").exists() else []
        )
        reports.sort(key=lambda d: int(d.get("report_number") or 0))
        for doc in reports[: limit or len(reports)]:
            try:
                records.append(
                    report_record(
                        doc,
                        snapshot_id=snapshot_id,
                        incident_ids=membership.get(int(doc.get("report_number") or 0), []),
                        include_text=include_text,
                    )
                )
            except ValueError as exc:
                warnings.append(f"report skipped: {exc}")

    return {
        "snapshot_id": snapshot_id,
        "records": records,
        "warnings": warnings,
        "counts": {
            "incidents_read": len(incidents),
            "incidents": sum(1 for r in records if r.source.source_type == "ai_incident_summary"),
            "reports": sum(1 for r in records if r.source.source_type == "ai_incident_report"),
            "with_full_text": sum(
                1 for r in records if r.source.raw_metadata.get("text_completeness") == "full_text"
            ),
        },
    }
