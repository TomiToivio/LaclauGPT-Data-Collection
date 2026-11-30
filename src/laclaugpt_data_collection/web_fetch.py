"""Safe external-link fetching for canonical WEB child records.

The fetcher is deliberately small and synchronous. Callers invoke it only after the
originating record is durably stored. Failures are returned as data and never invalidate
the parent record.
"""

from __future__ import annotations

import ipaddress
import re
import socket
import subprocess
import zlib
from dataclasses import dataclass
from datetime import UTC, datetime
from html import unescape
from typing import Callable
from urllib.parse import urljoin, urlsplit

import httpx

from .models import (
    CanonicalRecord,
    CollectionProvenance,
    ContentSection,
    MediaReference,
    RawCaptureSection,
    SourceSection,
    canonicalize_source_url,
)
from .realtime import extract_external_urls

_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
_TAG_RE = re.compile(r"<[^>]+>")
#: Publication time in the shapes public pages actually use. The OpenGraph/meta
#: form is the one most blogs emit; JSON-LD is what Next.js and most CMS themes emit
#: instead, and a bare <time datetime> is common on hand-built sites. Reading only
#: the first form made #321's article route yield undated children -- which the
#: handoff then excludes -- on exactly those pages.
_PUBLISHED_PATTERNS = (
    re.compile(r"(?:article:published_time|datePublished)[^>]+content=[\"']([^\"']+)", re.I),
    re.compile(r"\"datePublished\"\s*:\s*\"([^\"]+)\"", re.I),
    re.compile(r"<time[^>]+datetime=[\"']([^\"']+)[\"']", re.I),
)
_ALLOWED_TYPES = (
    "text/html",
    "text/plain",
    "application/pdf",
    "application/xml",
    "text/xml",
    "application/xhtml+xml",
)


@dataclass(frozen=True)
class WebFetchOutcome:
    url: str
    record: CanonicalRecord | None
    error: str = ""
    status_code: int | None = None
    diagnostics: dict[str, str | int | float] | None = None


# Body checks apply to HTTPX's already-decoded response.content, since HTTPX
# normally processes Content-Encoding automatically. A remaining compressed
# signature indicates double encoding or a mislabeled origin/WAF response.
_MAX_REPLACEMENT_SHARE = 0.10
_MAX_CONTROL_SHARE = 0.01


def _compressed_magic(body: bytes) -> str | None:
    if body.startswith(b"\x1f\x8b"):
        return "gzip"
    if body.startswith(b"\x28\xb5\x2f\xfd") or body.startswith(b"\x50\x2a\x4d\x18"):
        return "zstd"
    if (
        len(body) >= 2
        and body[0] & 15 == 8
        and (body[0] >> 4) <= 7
        and (body[0] * 256 + body[1]) % 31 == 0
    ):
        return "zlib"
    # Brotli has no reliable fixed magic header; the text plausibility test
    # below catches undecodable Brotli bodies without false positives on Unicode.
    return None


def _declared_charset(response: httpx.Response) -> str:
    """Prefer an explicit HTTP charset, otherwise UTF-8 (never guessed latin-1)."""
    for parameter in response.headers.get("content-type", "").split(";")[1:]:
        key, separator, value = parameter.strip().partition("=")
        if separator and key.casefold() == "charset":
            return value.strip().strip(chr(34) + chr(39)) or "utf-8"
    return "utf-8"


def _decode_text_body(
    body: bytes, encoding: str, *, max_bytes: int
) -> tuple[str | None, dict[str, str | int | float]]:
    details: dict[str, str | int | float] = {"byte_length": len(body)}
    magic = _compressed_magic(body)
    if magic:
        details["compressed_magic"] = magic
        if magic == "zstd":
            return None, {**details, "reason": "binary_body_rejected"}
        try:
            inflater = zlib.decompressobj(
                16 + zlib.MAX_WBITS if magic == "gzip" else zlib.MAX_WBITS
            )
            inflated = inflater.decompress(body, max_bytes + 1)
            if len(inflated) > max_bytes or not inflater.eof or inflater.unused_data:
                return None, {**details, "reason": "binary_body_rejected"}
            inflated += inflater.flush()
            if len(inflated) > max_bytes:
                return None, {**details, "reason": "binary_body_rejected"}
            body = inflated
            details["decompressed_bytes"] = len(body)
        except zlib.error:
            return None, {**details, "reason": "binary_body_rejected"}
    try:
        decoded = body.decode(encoding, errors="strict")
        details["replacement_count"] = 0
    except (UnicodeError, LookupError):
        try:
            decoded = body.decode(encoding, errors="replace")
        except LookupError:
            decoded = body.decode("utf-8", errors="replace")
        details["replacement_count"] = decoded.count("\ufffd")
    count = max(1, len(decoded))
    replacements = decoded.count("\ufffd")
    controls = sum(ord(char) < 32 and char not in "\n\r\t" or ord(char) == 127 for char in decoded)
    details.update(
        replacement_count=replacements,
        replacement_share=round(replacements / count, 4),
        control_count=controls,
        control_share=round(controls / count, 4),
    )
    if (
        replacements / count > _MAX_REPLACEMENT_SHARE
        or controls / count > _MAX_CONTROL_SHARE
        or controls >= 5
    ):
        return None, {**details, "reason": "binary_body_rejected"}
    return decoded, details


def external_urls_for_record(record: CanonicalRecord) -> list[str]:
    """Return preserved expanded links plus links visible in normalized text."""
    candidates = list(record.source.raw_metadata.get("external_urls") or [])
    candidates.extend(extract_external_urls(record.content.text, originating_url=record.source_url))
    found: list[str] = []
    seen: set[str] = set()
    for value in candidates:
        canonical = canonicalize_source_url(str(value))
        if canonical and canonical not in seen:
            seen.add(canonical)
            found.append(canonical)
    return found


def _public_host(url: str) -> bool:
    """Reject localhost/private/link-local targets before each HTTP request."""
    host = urlsplit(url).hostname
    if not host or host.lower() in {"localhost", "localhost.localdomain"}:
        return False
    try:
        addresses = {item[4][0] for item in socket.getaddrinfo(host, None)}
    except OSError:
        return False
    if not addresses:
        return False
    for address in addresses:
        try:
            ip = ipaddress.ip_address(address)
        except ValueError:
            return False
        if not ip.is_global:
            return False
    return True


def _html_text(value: str) -> str:
    text = _TAG_RE.sub(" ", value)
    return " ".join(unescape(text).split())


def _title(value: str) -> str | None:
    match = _TITLE_RE.search(value)
    return _html_text(match.group(1))[:500] if match else None


def _published(value: str) -> str | None:
    for pattern in _PUBLISHED_PATTERNS:
        match = pattern.search(value)
        if match:
            return match.group(1).strip()
    return None


def fetch_html_page(
    url: str,
    *,
    timeout_seconds: float = 20.0,
    max_bytes: int = 5_000_000,
    transport: httpx.BaseTransport | None = None,
    host_validator: Callable[[str], bool] = _public_host,
) -> tuple[str, str] | None:
    """Fetch a page for *discovery* only: ``(final_url, html)`` or ``None``.

    This produces no record on purpose. It exists so the stage can learn which
    documents a ``web_source`` homepage publishes (#321), and it deliberately shares
    the same host validation and size limits as :func:`fetch_web_child` so discovery
    cannot reach anywhere the fetcher could not.
    """
    current = canonicalize_source_url(url)
    if urlsplit(current).scheme not in {"http", "https"}:
        return None
    try:
        with httpx.Client(
            timeout=timeout_seconds,
            follow_redirects=False,
            transport=transport,
            headers={"User-Agent": "LaclauGPT-Data-Collection/0.1 research fetcher"},
        ) as client:
            requested = current
            seen: set[str] = set()
            for _ in range(5):
                if requested in seen or not host_validator(requested):
                    return None
                seen.add(requested)
                response = client.send(client.build_request("GET", requested), stream=True)
                location = response.headers.get("location")
                if response.status_code in {301, 302, 303, 307, 308} and location:
                    response.close()
                    requested = urljoin(requested, location)
                    current = canonicalize_source_url(requested)
                    continue
                if response.status_code >= 400:
                    return None
                content_type = response.headers.get("content-type", "").split(";", 1)[0].lower()
                if "html" not in content_type:
                    return None
                collected = bytearray()
                for chunk in response.iter_bytes():
                    collected.extend(chunk)
                    if len(collected) > max_bytes:
                        return None
                body = bytes(collected)
                if len(body) > max_bytes:
                    return None
                decoded, _details = _decode_text_body(
                    body, _declared_charset(response), max_bytes=max_bytes
                )
                return (current, decoded) if decoded is not None else None
    except Exception:  # noqa: BLE001 - discovery must never fail collection
        return None
    return None


def fetch_web_child(
    url: str,
    parent: CanonicalRecord,
    *,
    collection_id: str = "ai26",
    arena: str = "",
    timeout_seconds: float = 20.0,
    max_bytes: int = 5_000_000,
    transport: httpx.BaseTransport | None = None,
    host_validator: Callable[[str], bool] = _public_host,
    text_only: bool = False,
) -> WebFetchOutcome:
    """Fetch one public HTTP(S) target and map it to a canonical WEB child record."""
    current = canonicalize_source_url(url)
    if urlsplit(current).scheme not in {"http", "https"}:
        return WebFetchOutcome(current, None, "unsupported_scheme")

    try:
        with httpx.Client(
            timeout=timeout_seconds,
            follow_redirects=False,
            transport=transport,
            headers={"User-Agent": "LaclauGPT-Data-Collection/0.1 research fetcher"},
        ) as client:
            response = None
            original = current
            seen: set[str] = set()
            # `requested` is the exact URL handed to the server for the current
            # hop; `current` is its canonical form, used only as the record
            # identity. The two are tracked separately on purpose: the canonical
            # form strips a trailing slash, so requesting the canonical URL and
            # then comparing canonical forms makes a site that redirects
            # "/blog" -> "/blog/" look like an unbreakable loop. The loop guard
            # therefore keys on the raw requested URL, and redirects are followed
            # from the server's raw Location (#205).
            requested = current
            for _ in range(5):
                if requested in seen:
                    return WebFetchOutcome(current, None, "redirect_loop")
                seen.add(requested)
                if not host_validator(requested):
                    return WebFetchOutcome(current, None, "unsafe_or_unresolvable_host")
                response = (
                    client.send(client.build_request("GET", requested), stream=True)
                    if text_only
                    else client.get(requested)
                )
                if response.status_code in {301, 302, 303, 307, 308}:
                    location = response.headers.get("location")
                    if not location:
                        return WebFetchOutcome(current, None, "redirect_without_location")
                    response.close()
                    requested = urljoin(requested, location)
                    current = canonicalize_source_url(requested)
                    continue
                break
            if response is None:
                return WebFetchOutcome(current, None, "no_response")
            response.raise_for_status()
            content_type = (
                response.headers.get("content-type", "application/octet-stream")
                .split(";", 1)[0]
                .lower()
            )
            if not any(content_type.startswith(value) for value in _ALLOWED_TYPES):
                return WebFetchOutcome(current, None, f"unsupported_content_type:{content_type}")
            if text_only:
                if not (
                    content_type.startswith("text/") or content_type == "application/xhtml+xml"
                ):
                    return WebFetchOutcome(current, None, "non_text_response")
                chunks = bytearray()
                for chunk in response.iter_bytes():
                    chunks.extend(chunk)
                    if len(chunks) > max_bytes:
                        return WebFetchOutcome(current, None, "response_too_large")
                body = bytes(chunks)
            else:
                body = response.content[: max_bytes + 1]
            if len(body) > max_bytes:
                return WebFetchOutcome(current, None, "response_too_large")
    except httpx.HTTPStatusError as exc:
        return WebFetchOutcome(current, None, "http_error", exc.response.status_code)
    except httpx.DecodingError:
        return WebFetchOutcome(
            current,
            None,
            "binary_body_rejected",
            diagnostics={"reason": "content_encoding_decode_failed"},
        )
    except Exception as exc:  # noqa: BLE001
        return WebFetchOutcome(current, None, str(exc)[:300])

    text = ""
    title = None
    published_at = None
    author = ""
    media: list[MediaReference] = []
    diagnostics: dict[str, str | int | float] = {"byte_length": len(body), "replacement_count": 0}
    if content_type == "application/pdf":
        media.append(MediaReference(kind="pdf", url=current, media_index=0))
    else:
        decoded, diagnostics = _decode_text_body(
            body, response.encoding or "utf-8", max_bytes=max_bytes
        )
        if decoded is None:
            diagnostics["http_content_type"] = content_type
            return WebFetchOutcome(current, None, "binary_body_rejected", diagnostics=diagnostics)
        if "html" in content_type:
            title = _title(decoded)
            published_at = _published(decoded)
            if text_only:
                from .extraction.html import extract_visible_text

                text = extract_visible_text(decoded).text[:200_000]
                match = re.search(
                    r'<meta[^>]+(?:name|property)=["\'](?:author|article:author)["\'][^>]+content=["\']([^"\']+)',
                    decoded,
                    re.I,
                )
                if match:
                    author = unescape(match.group(1)).strip()[:500]
            else:
                text = _html_text(decoded)[:200_000]
        else:
            text = decoded[:200_000]

    fetched_at = datetime.now(UTC).isoformat()
    source = SourceSection(
        platform="web",
        source_type="WEB",
        author=author,
        created_at=published_at,
        collected_at=fetched_at,
        collector="external-link-fetcher",
        collection_method="http",
        parent_source_url=parent.source_url,
        raw_metadata={
            "collection_id": collection_id,
            "arena": arena,
            "discovered_via": parent.source_url,
            "original_link": original,
            "final_url": current,
            "http_content_type": content_type,
            "text_decode": diagnostics,
        },
    )
    child = CanonicalRecord(
        source_url=current,
        raw_capture=RawCaptureSection(
            payload=None,
            content_type=content_type,
            captured_at=fetched_at,
            metadata={"byte_size": len(body), "body_not_inlined": True, "text_decode": diagnostics},
        ),
        source=source,
        content=ContentSection(text=text, title=title, media_references=media),
        provenance=[
            CollectionProvenance(
                module="external-link-fetcher",
                captured_at=fetched_at,
                visited_url=original,
                transformations=["follow-safe-redirects", "fetch-web-child"],
                metadata={
                    "collection_id": collection_id,
                    "arena": arena,
                    "parent_source_url": parent.source_url,
                    "text_decode": diagnostics,
                },
            )
        ],
    )
    child.refresh_human_readable()
    return WebFetchOutcome(current, child)


#: Transport names recorded beside a fetched document. A publisher that refuses one client and serves
#: another is a fact about the source, so which transport fetched it belongs in the record (#528).
HTTPX_TRANSPORT = "httpx"
CURL_TRANSPORT = "curl"

#: curl's TLS/HTTP fingerprint differs from httpx's, which is the whole reason for the fallback: three of
#: the #508 sources answer 403 to every User-Agent through httpx and 200 to curl with the same string.
CURL_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:132.0) Gecko/20100101 Firefox/132.0 "
    "LaclauGPT-research/0.1 (+https://github.com/TomiToivio/LaclauGPT-Data-Collection)"
)

_META_MARKER = b"\n__LACLAUGPT_META__"
_META_RE = re.compile(rb"__LACLAUGPT_META__(\d{3})\|([^|]*)\|(.*)", re.S)


def _run_curl(command: list[str], max_bytes: int) -> bytes:
    completed = subprocess.run(  # noqa: S603 - argv list, no shell, constant binary
        command, capture_output=True, timeout=60, check=False
    )
    return completed.stdout[: max_bytes + 4096]


def fetch_with_curl(
    url: str,
    *,
    timeout_seconds: float = 20.0,
    max_bytes: int = 5_000_000,
    host_validator: Callable[[str], bool] = _public_host,
    runner: Callable[[list[str], int], bytes] | None = None,
) -> tuple[str, str, str] | None:
    """Fetch one public HTML page with curl, returning ``(final_url, html, CURL_TRANSPORT)``.

    Bounded exactly like :func:`fetch_html_page` — same scheme rule, same host validator, same size cap,
    same five redirects — because a fallback that reaches further than the primary transport is not a
    fallback, it is a bypass. A non-200, a non-HTML content type or an oversized body is ``None``.
    """
    current = canonicalize_source_url(url)
    if urlsplit(current).scheme not in {"http", "https"} or not host_validator(current):
        return None
    command = [
        "curl",
        "-sS",
        "-L",
        "--compressed",
        "--max-time",
        str(int(timeout_seconds)),
        "--max-filesize",
        str(max_bytes),
        "--max-redirs",
        "5",
        "-A",
        CURL_USER_AGENT,
        "-H",
        "Accept: text/html,application/xhtml+xml",
        "-w",
        _META_MARKER.decode() + "%{http_code}|%{content_type}|%{url_effective}",
        current,
    ]
    try:
        raw = (runner or _run_curl)(command, max_bytes)
    except (OSError, subprocess.SubprocessError):
        return None
    body, _, meta = raw.rpartition(_META_MARKER)
    match = _META_RE.search(_META_MARKER + meta)
    if match is None:
        return None
    status, content_type, effective = match.groups()
    if status != b"200" or b"html" not in content_type.lower():
        return None
    if len(body) > max_bytes:
        return None
    decoded, _details = _decode_text_body(body, "utf-8", max_bytes=max_bytes)
    if decoded is None:
        return None
    return (
        canonicalize_source_url(effective.decode("utf-8", "replace") or current),
        decoded,
        CURL_TRANSPORT,
    )


def fetch_html_page_with_transport(
    url: str,
    *,
    timeout_seconds: float = 20.0,
    max_bytes: int = 5_000_000,
    transport: httpx.BaseTransport | None = None,
    host_validator: Callable[[str], bool] = _public_host,
    curl_runner: Callable[[list[str], int], bytes] | None = None,
) -> tuple[str, str, str] | None:
    """``(final_url, html, transport)`` — httpx first, curl only when httpx refuses.

    The fallback exists for publishers that block on client fingerprint rather than on User-Agent
    (measured on the #508 sources), and it is opt-in by calling this function: existing callers of
    :func:`fetch_html_page` keep exactly one transport and one set of failure semantics.
    """
    got = fetch_html_page(
        url,
        timeout_seconds=timeout_seconds,
        max_bytes=max_bytes,
        transport=transport,
        host_validator=host_validator,
    )
    if got is not None:
        return (got[0], got[1], HTTPX_TRANSPORT)
    return fetch_with_curl(
        url,
        timeout_seconds=timeout_seconds,
        max_bytes=max_bytes,
        host_validator=host_validator,
        runner=curl_runner,
    )
