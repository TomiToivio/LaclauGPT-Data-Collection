"""Canonical, storage-neutral data models for LaclauGPT Collection.

Collection owns source identity, raw source preservation, normalized source metadata,
source-derived content and collection provenance. Analysis enriches the same logical
record later. The four-layer research contract is additive: raw capture, intermediate
stage output, canonical analysis and a researcher-readable summary must survive every
storage adapter.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SCHEMA_VERSION = "1.1.0"
_TRACKING_KEYS = {"fbclid", "gclid", "mc_cid", "mc_eid"}

#: Hosts that serve the same X/Twitter posts (#478). ``source_url`` is the record's identity — it is the
#: ``source_url`` half of the ``routing_source_unique`` index — so two captures of one post under different
#: hosts or share parameters become two documents. X links share as ``?s=20`` / ``?t=…&s=19`` / ``?a=…``,
#: which are not tracking parameters in the usual sense but behave exactly like them for identity.
_X_HOSTS = frozenset(
    {"x.com", "www.x.com", "mobile.x.com", "twitter.com", "www.twitter.com", "mobile.twitter.com"}
)
_X_SHARE_PARAMS = frozenset({"s", "t", "a", "ref_src", "ref_url"})

#: ``https://`` is the only scheme X serves, so the scheme is pinned rather than carried through. Pinning
#: it for these hosts only leaves every other URL's scheme untouched.
_X_CANONICAL_HOST = "x.com"


def canonicalize_source_url(value: str) -> str:
    """Deterministically normalize a web URL while preserving URI-like IDs.

    Identity, not display: the same post, page or document must reduce to one string. Scheme and host are
    lowercased, a trailing slash is dropped, and tracking parameters are removed.

    For X/Twitter hosts this additionally (a) maps ``twitter.com`` and the ``www.``/``mobile.`` variants to
    ``x.com`` and pins the scheme to ``https``, and (b) removes the share parameters X appends
    (``s``, ``t``, ``a``, ``ref_src``, ``ref_url``). Without that, a post collected on one localhost and
    re-collected on another is two documents, which is what #478 was filed about.
    """
    value = value.strip()
    if not value:
        return value
    parts = urlsplit(value)
    if parts.scheme in {"http", "https"} and parts.netloc:
        netloc = parts.netloc.lower()
        scheme = parts.scheme.lower()
        is_x = netloc in _X_HOSTS
        if is_x:
            netloc = _X_CANONICAL_HOST
            scheme = "https"
        query = [
            (key, val)
            for key, val in parse_qsl(parts.query, keep_blank_values=True)
            if not key.lower().startswith("utm_")
            and key.lower() not in _TRACKING_KEYS
            and not (is_x and key.lower() in _X_SHARE_PARAMS)
        ]
        path = parts.path
        if path != "/":
            path = path.rstrip("/")
        return urlunsplit(
            (
                scheme,
                netloc,
                path,
                urlencode(query, doseq=True),
                "",
            )
        )
    return value


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CollectionProvenance(Model):
    provenance_id: str = ""
    stage: str = "collection"
    collector: str = "laclaugpt-data-collection"
    collector_version: str = "0.1.0"
    captured_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    created_at: str | None = None
    capture_id: str = ""
    run_id: str = ""
    method: str = ""
    module: str = ""
    module_version: str = ""
    git_commit: str = ""
    model: str | None = None
    model_version: str | None = None
    visited_url: str = ""
    api_url: str = ""
    input_refs: list[str] = Field(default_factory=list)
    transformations: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class RawCaptureSection(Model):
    """Lossless source material received by the collector.

    Production collectors should retain the exact payload inline, an immutable raw_ref,
    or both. Compatibility imports may carry a reconstructed snapshot but must mark it in
    metadata rather than claiming it is byte-for-byte source material.
    """

    ref: str | None = None
    payload: Any | None = None
    checksum: str | None = None
    content_type: str | None = None
    captured_at: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @property
    def preserved(self) -> bool:
        return bool(self.ref) or self.payload is not None


class IntermediateSection(Model):
    """Lossless preprocessing/stage outputs retained before final analysis."""

    asr: list[dict[str, Any]] = Field(default_factory=list)
    ocr: list[dict[str, Any]] = Field(default_factory=list)
    frames: list[dict[str, Any]] = Field(default_factory=list)
    frame_analysis: list[dict[str, Any]] = Field(default_factory=list)
    translations: list[dict[str, Any]] = Field(default_factory=list)
    stage_outputs: dict[str, Any] = Field(default_factory=dict)


class HumanReadableSection(Model):
    summary: str = ""
    markdown: str = ""
    generated_at: str | None = None
    generator: str = "laclaugpt-data-collection"
    sections: dict[str, str] = Field(default_factory=dict)


class MediaReference(Model):
    kind: str = ""
    media_type: str = ""
    ref: str = ""
    url: str = ""
    media_index: int = 0
    local_ref: str = ""
    object_ref: str = ""
    checksum: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)


class SourceLocation(Model):
    """Factual location metadata provided directly by the source.

    Collection preserves source-provided place names/coordinates and their provenance.
    Geocoder-, model- or researcher-inferred locations belong to downstream analysis and
    must never be written here as if they were source truth.
    """

    name: str = ""
    country: str = ""
    region: str = ""
    locality: str = ""
    latitude: float | None = None
    longitude: float | None = None
    source_field: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)


class SourceSection(Model):
    platform: str = ""
    source_type: str = ""
    author: str = ""
    author_fullname: str = ""
    created_at: str | None = None
    #: ISO-8601 UTC twin of ``created_at`` (#390). The raw string is source text and stays
    #: exactly as the feed emitted it; this derived field exists so recency queries and
    #: staleness alarms stop depending on which of the store's timestamp shapes a row happens
    #: to carry (ISO, RFC-2822, epoch millis). It is ``None`` when the raw value does not
    #: parse: a date is never invented from an unrecognised string.
    created_at_iso: str | None = None
    collected_at: str | None = None
    collector: str = ""
    collection_method: str = ""
    language: str = ""
    country: str = ""
    locations: list[SourceLocation] = Field(default_factory=list)
    parent_source_url: str | None = None
    raw_metadata: dict[str, Any] = Field(default_factory=dict)
    raw_ref: str | None = None

    @model_validator(mode="after")
    def _derive_created_at_iso(self) -> "SourceSection":
        """Populate ``created_at_iso`` at construction, without touching ``created_at``.

        The import is function-local because ``realtime`` imports this module; deriving here
        rather than in each collector is what makes the guarantee hold for every write path
        (Laskin runner, web fetch, interoperability, legacy adapters) instead of the one a
        bug report happened to name.
        """
        if self.created_at_iso is None and self.created_at:
            from .realtime import parse_source_time

            parsed = parse_source_time(self.created_at)
            if parsed is not None:
                self.created_at_iso = parsed.isoformat()
        return self


class ContentSection(Model):
    text: str = ""
    title: str | None = None
    language: str | None = None
    translated_text: str | None = None
    transcripts: list[dict[str, Any]] = Field(default_factory=list)
    ocr: list[dict[str, Any]] = Field(default_factory=list)
    frames: list[dict[str, Any]] = Field(default_factory=list)
    media_references: list[MediaReference] = Field(default_factory=list)
    file_references: list[Any] = Field(default_factory=list)


class CanonicalRecord(Model):
    """Collection-populated portion of the project-wide canonical record."""

    fixture_version: str | None = None
    schema_version: str = SCHEMA_VERSION
    source_url: str
    source_native_ids: dict[str, str] = Field(default_factory=dict)
    raw_capture: RawCaptureSection = Field(default_factory=RawCaptureSection)
    source: SourceSection = Field(default_factory=SourceSection)
    content: ContentSection = Field(default_factory=ContentSection)
    intermediate: IntermediateSection = Field(default_factory=IntermediateSection)
    source_units: list[dict[str, Any]] = Field(default_factory=list)
    alignments: list[dict[str, Any]] = Field(default_factory=list)
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    analysis: dict[str, Any] = Field(default_factory=dict)
    human_readable: HumanReadableSection = Field(default_factory=HumanReadableSection)
    provenance: list[CollectionProvenance] = Field(default_factory=list)
    review: dict[str, Any] = Field(default_factory=dict)
    legacy: dict[str, Any] = Field(default_factory=dict)
    # Unified topical tags (#324). Multi-valued and independent of `sources[]`: a record keeps the source
    # collection it came from for provenance, and the tags say what the material is about. `tag_evidence`
    # carries one row per rule that fired, so a derived tag can always be told from a guess.
    tags: list[str] = Field(default_factory=list)
    tag_evidence: list[dict[str, Any]] = Field(default_factory=list)

    @field_validator("source_url")
    @classmethod
    def _canonicalize_identity(cls, value: str) -> str:
        normalized = canonicalize_source_url(value)
        if not normalized:
            raise ValueError("source_url or stable URI-like identifier is required")
        return normalized

    @property
    def dedup_key(self) -> str:
        return self.source_url

    def refresh_human_readable(self) -> None:
        """Create the collection-stage researcher summary without model inference."""
        source_bits = [self.source.platform or "source"]
        if self.source.author:
            source_bits.append(f"by {self.source.author}")
        source_line = " ".join(source_bits)
        text = (self.content.text or "").strip()
        preview = text[:500] + ("…" if len(text) > 500 else "")
        raw_status = self.raw_capture.ref or (
            "inline raw payload" if self.raw_capture.payload is not None else "raw capture unavailable"
        )
        summary = preview or f"Collected {source_line}."
        sections = {
            "source": f"{source_line}; identity: {self.source_url}",
            "raw_capture": str(raw_status),
            "content": preview or "No normalized text content.",
            "analysis": "Analysis has not yet been run.",
        }
        self.human_readable = HumanReadableSection(
            summary=summary,
            markdown=(
                f"# Research record\n\n## Source\n{sections['source']}\n\n"
                f"## Raw capture\n{sections['raw_capture']}\n\n"
                f"## Collected content\n{sections['content']}\n\n"
                "## Analysis\nAnalysis has not yet been run."
            ),
            generated_at=datetime.now(UTC).isoformat(),
            sections=sections,
        )


class NormalizedRecord(CanonicalRecord):
    """Compatibility constructor for existing collectors.

    Existing collectors may still construct the old flat envelope. Persisted output is
    the canonical nested record, so this is an adapter rather than a competing schema.
    """

    def __init__(self, **data: Any) -> None:
        original = dict(data)
        raw_payload = data.pop("raw_payload", None)
        raw_content_type = str(data.pop("raw_content_type", "") or "") or None
        raw_checksum = str(data.pop("raw_checksum", "") or "") or None
        raw_capture = data.get("raw_capture")

        if "source" not in data and ("platform" in data or "document_id" in data):
            document_id = str(data.pop("document_id", "") or "")
            platform = str(data.pop("platform", "") or "")
            source_url = str(data.pop("source_url", "") or "")
            # Issue #607: the acquisition method is a fact the collector observed, so it is
            # carried into `source` rather than left to the schema default. A collector that does
            # not know how it fetched leaves it empty: an unknown method must stay unknown, and
            # inferring one from the platform would invent an observation nobody made.
            collection_method = str(data.pop("collection_method", "") or "")
            if not source_url:
                if not document_id:
                    raise ValueError("source_url or document_id is required")
                source_url = f"{platform or 'source'}:{document_id}"
            timestamp = str(data.pop("timestamp", "") or "")
            # Collection time is a different fact from source publication time and must not be
            # confused with it: `source_publication_time()` deliberately ignores collection
            # timestamps so that a missing source time stays explicit. Adapters that know only
            # when they fetched call this out separately.
            collected_at = str(data.pop("collected_at", "") or "") or None
            # Issue #607: a collector that only knows when it fetched must still record that
            # fact, because `source.collected_at` is the post-level collection timestamp the
            # canonical contract requires. Measured on 2026-12-06: 22 507 of 24 500 AI26
            # records and all 57 FI27 records stored `collected_at: null` even though every
            # collector already stamps `collection_provenance.captured_at`. Only fill it when
            # the collector said nothing, and never from source publication time: the two are
            # different facts and a publication date must not become a capture stamp.
            if collected_at is None:
                provenance = data.get("collection_provenance")
                captured = getattr(provenance, "captured_at", None)
                if not captured and isinstance(provenance, dict):
                    captured = provenance.get("captured_at")
                if captured:
                    collected_at = str(captured)
            unix_timestamp = int(data.pop("unix_timestamp", 0) or 0)
            author = str(data.pop("author", "") or "")
            author_fullname = str(data.pop("author_fullname", "") or "")
            language = str(data.pop("language", "") or "")
            parent_document_id = data.pop("parent_document_id", None)
            hashtags = list(data.pop("hashtags", []) or [])
            mentions = list(data.pop("mentions", []) or [])
            engagement = dict(data.pop("engagement", {}) or {})
            media_references = list(data.pop("media_references", []) or [])
            raw_ref = str(data.pop("raw_ref", "") or "")
            collection_provenance = data.pop("collection_provenance", None)
            provenance = [collection_provenance] if collection_provenance is not None else []
            captured_at = getattr(collection_provenance, "captured_at", None)
            if isinstance(collection_provenance, dict):
                captured_at = collection_provenance.get("captured_at")
            if raw_capture is None:
                if raw_payload is None and not raw_ref:
                    raw_payload = original
                    raw_meta = {"preservation": "compatibility-derived-constructor-snapshot"}
                else:
                    raw_meta = {"preservation": "exact-or-durable-reference"}
                raw_capture = RawCaptureSection(
                    ref=raw_ref or None,
                    payload=raw_payload,
                    checksum=raw_checksum,
                    content_type=raw_content_type,
                    captured_at=str(captured_at) if captured_at else None,
                    metadata=raw_meta,
                )
            data.update(
                source_url=source_url,
                schema_version=SCHEMA_VERSION,
                source_native_ids=(
                    {
                        key: value
                        for key, value in {
                            "document_id": document_id,
                            "parent_document_id": (
                                str(parent_document_id) if parent_document_id not in (None, "") else ""
                            ),
                        }.items()
                        if value
                    }
                ),
                raw_capture=raw_capture,
                source=SourceSection(
                    platform=platform,
                    collection_method=collection_method,
                    author=author,
                    author_fullname=author_fullname,
                    created_at=timestamp or None,
                    collected_at=collected_at,
                    language=language,
                    raw_ref=raw_ref or None,
                    raw_metadata={
                        "unix_timestamp": unix_timestamp,
                        "hashtags": hashtags,
                        "mentions": mentions,
                        "engagement": engagement,
                        "parent_document_id": parent_document_id,
                    },
                ),
                content=ContentSection(
                    text=str(data.pop("text", "") or ""),
                    language=language or None,
                    media_references=media_references,
                ),
                provenance=provenance,
            )
        else:
            data["schema_version"] = SCHEMA_VERSION
            if raw_capture is None:
                source = data.get("source")
                source_ref = ""
                if isinstance(source, SourceSection):
                    source_ref = source.raw_ref or ""
                elif isinstance(source, dict):
                    source_ref = str(source.get("raw_ref") or "")
                data["raw_capture"] = RawCaptureSection(
                    ref=source_ref or None,
                    payload=raw_payload,
                    checksum=raw_checksum,
                    content_type=raw_content_type,
                    metadata={
                        "preservation": (
                            "exact-or-durable-reference"
                            if raw_payload is not None or source_ref
                            else "compatibility-missing-original"
                        )
                    },
                )
        super().__init__(**data)
        if not self.human_readable.summary:
            self.refresh_human_readable()

    @property
    def document_id(self) -> str:
        return self.source_native_ids.get("document_id", "")

    @property
    def platform(self) -> str:
        return self.source.platform

    @property
    def author(self) -> str:
        return self.source.author

    @property
    def author_fullname(self) -> str:
        return self.source.author_fullname

    @property
    def timestamp(self) -> str:
        return self.source.created_at or ""

    @property
    def unix_timestamp(self) -> int:
        value = self.source.raw_metadata.get("unix_timestamp", 0)
        return int(value or 0)

    @property
    def parent_document_id(self) -> str | None:
        """Legacy flat-envelope compatibility for reply/comment parent identity."""
        value = self.source.raw_metadata.get("parent_document_id")
        return None if value in (None, "") else str(value)

    @property
    def text(self) -> str:
        return self.content.text

    @property
    def language(self) -> str:
        return self.source.language or self.content.language or ""

    @property
    def hashtags(self) -> list[str]:
        return list(self.source.raw_metadata.get("hashtags", []) or [])

    @property
    def mentions(self) -> list[str]:
        return list(self.source.raw_metadata.get("mentions", []) or [])

    @property
    def engagement(self) -> dict[str, Any]:
        return dict(self.source.raw_metadata.get("engagement", {}) or {})

    @property
    def media_references(self) -> list[MediaReference]:
        return self.content.media_references

    @property
    def raw_ref(self) -> str:
        return self.raw_capture.ref or self.source.raw_ref or ""

    @property
    def collection_provenance(self) -> CollectionProvenance | None:
        return self.provenance[-1] if self.provenance else None
