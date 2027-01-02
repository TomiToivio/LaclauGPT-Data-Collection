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
import time
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from html import unescape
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
from .realtime import extract_external_urls, parse_source_time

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
#: A CMS that embeds its page objects in a JavaScript literal exposes the publication time there and
#: nowhere else (#714). The pattern must be scoped to the page's *own* object: the Eduskunta announcement
#: page carries ~40 `startPublish` values (navigation pages, tag pages, content blocks), and the first
#: one on the page belongs to the site's front page, dated 2025. Matching the first, or the largest,
#: would silently mis-date the record. `routeSegment` is the object's own identity and precedes its
#: `startPublish`, so the pair is what makes the match evidence rather than a guess.
_ROUTE_SCOPED_PUBLISH = re.compile(
    r"routeSegment:\s*['\"](?P<slug>[^'\"]+)['\"][^}]{0,600}?startPublish:\s*['\"](?P<date>[^'\"]+)['\"]",
    re.I,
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


_PARLIAMENTARY_DOMAINS = frozenset(
    {"finlex.fi", "www.finlex.fi", "eduskunta.fi", "www.eduskunta.fi"}
)
_DATE_HEADER = re.compile(
    r"(?<![\d.])(?P<day>[0-3]?\d)\.(?P<month>[01]?\d)\.(?P<year>20\d{2})(?![\d.])"
)


def _legislative_document_date(html: str, url: str) -> str | None:
    """Extract a clearly labelled document date, never an arbitrary date in a debate.

    Only the official Finnish legislative domains get this fallback. A header such as
    '22.10.2026' can be a publication date, whereas a date buried in a parliamentary
    consideration history is not sufficient evidence for publication time.
    """
    if (urlsplit(url).hostname or "").casefold() not in _PARLIAMENTARY_DOMAINS:
        return None
    visible = _html_text(html)
    for match in re.finditer(
        r"(?:Julkaistu|Julkaisupäivä|Antopäivä|Annettu|Päiväys|"
        r"Published|Publication date)\s*:?\s*"
        r"(?P<stamp>[0-3]?\d\.[01]?\d\.20\d{2})",
        visible[:12000],
        re.I,
    ):
        stamp = match.group("stamp")
        parsed = parse_source_time(stamp)
        if parsed is None:
            # A labelled Finnish header may carry the date without a time ("Julkaistu:
            # 22.10.2026"). Parsed here rather than in the shared formats, so an unlabelled
            # date in a consideration history stays undated.
            try:
                parsed = datetime.strptime(stamp, "%d.%m.%Y").replace(tzinfo=UTC)
            except ValueError:
                parsed = None
        if parsed is not None:
            return parsed.date().isoformat()
    # Finlex/Eduskunta document headers can put the date directly after the
    # document number; do not grab a random date from the whole document.
    header = visible[:500]
    if re.search(r"\b(?:HE|Hallituksen esitys)\s*\d{1,4}/20\d{2}\s*vp\b", header, re.I):
        match = _DATE_HEADER.search(header)
        if match is not None:
            parsed = parse_source_time(match.group(0))
            if parsed is not None:
                return parsed.date().isoformat()
    return None


def _page_slug(url: str) -> str:
    """The last non-empty path segment, which is the CMS's `routeSegment` for that page."""
    path = urlsplit(url).path if url else ""
    segments = [segment for segment in path.split("/") if segment]
    return segments[-1] if segments else ""


def _route_scoped_publish(value: str, url: str) -> str | None:
    """The publication time of *this* page's own embedded object, or None.

    Only a match whose `routeSegment` equals the URL's last path segment is accepted. A page whose slug
    appears in its own object but not in the markup returns None rather than borrowing a neighbouring
    page's date: an undated record is excluded by the handoff, which is visible; a wrongly dated one is
    not.
    """
    slug = _page_slug(url)
    if not slug:
        return None
    for match in _ROUTE_SCOPED_PUBLISH.finditer(value):
        if match.group("slug").strip().lower() == slug.lower():
            return match.group("date").strip()
    return None


def _published(value: str, *, url: str = "") -> str | None:
    for pattern in _PUBLISHED_PATTERNS:
        match = pattern.search(value)
        if match:
            return match.group(1).strip()
    scoped = _route_scoped_publish(value, url)
    if scoped:
        return scoped
    return _legislative_document_date(value, url)


HTTPX_TRANSPORT = "httpx"
CURL_TRANSPORT = "curl"
#: curl writes the status, content type and effective URL after the body, separated by this marker, so one
#: subprocess call carries what three parses of its stderr would otherwise guess at.
_CURL_MARKER = b"\n__LACLAUGPT_META__"


def _run_curl(command: list[str], max_bytes: int) -> bytes:
    """Run curl and return its stdout. `max_bytes` bounds what curl may write out."""
    completed = subprocess.run(command, capture_output=True, timeout=60, check=False)
    return completed.stdout if completed.returncode == 0 else b""


def fetch_with_curl(
    url: str,
    *,
    max_bytes: int = 5_000_000,
    timeout_seconds: float = 20.0,
    host_validator: Callable[[str], bool] = _public_host,
    runner: Callable[[list[str], int], bytes] | None = None,
    user_agent: str = "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0",
) -> tuple[str, str] | None:
    """Fetch a page with curl, bounded exactly like the httpx path.

    Some publishers refuse every Python client on fingerprint (TLS/HTTP2/header order) while accepting
    curl with the same User-Agent string, so this is a second *client*, not a second policy: http(s) only,
    the same host validator before the shell is reached, the same size limit, five redirects, non-200 and
    non-HTML refused. A fallback that reaches further than the primary is a bypass, not a fallback.
    """
    current = canonicalize_source_url(url)
    if urlsplit(current).scheme not in {"http", "https"}:
        return None
    if not host_validator(current):
        return None

    run = runner or _run_curl
    seen: set[str] = set()
    deadline = time.monotonic() + timeout_seconds
    for _ in range(5):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        parsed = urlsplit(current)
        if (
            parsed.scheme not in {"http", "https"}
            or parsed.username
            or parsed.password
            or current in seen
            or not host_validator(current)
        ):
            return None
        seen.add(current)
        # Never allow curl to follow an unchecked redirect or read local curlrc.
        command = [
            "curl",
            "--disable",
            "--silent",
            "--show-error",
            "--proto",
            "=http,https",
            "--max-filesize",
            str(max_bytes),
            "--max-time",
            str(remaining),
            "--user-agent",
            user_agent,
            "--header",
            "Accept: text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "--write-out",
            "\n__LACLAUGPT_META__%{http_code}|%{content_type}|%{url_effective}|%{redirect_url}",
            "--",
            current,
        ]
        try:
            raw = run(command, max_bytes)
        except (OSError, subprocess.SubprocessError):
            return None
        if not isinstance(raw, (bytes, bytearray)) or _CURL_MARKER not in raw:
            return None
        body, meta = bytes(raw).rsplit(_CURL_MARKER, 1)
        try:
            status_text, content_type, final_url, *redirect = meta.decode("utf-8", "strict").split(
                "|", 3
            )
            status = int(status_text)
        except (ValueError, UnicodeError):
            return None
        if len(body) > max_bytes or not host_validator(final_url):
            return None
        if status in {301, 302, 303, 307, 308} and redirect and redirect[0]:
            target = urljoin(current, redirect[0])
            if urlsplit(current).scheme == "https" and urlsplit(target).scheme != "https":
                return None
            current = target
            continue
        if status != 200 or "html" not in content_type.split(";", 1)[0].lower():
            return None
        decoded, _details = _decode_text_body(body, "utf-8", max_bytes=max_bytes)
        if decoded is None:
            return None
        if re.search(
            r"just a moment|access denied|verify you are human|attention required",
            _title(decoded) or "",
            re.I,
        ):
            return None
        return canonicalize_source_url(final_url), decoded
    return None


def fetch_html_page_with_transport(
    url: str,
    **kwargs: object,
) -> tuple[str, str, str] | None:
    """Try httpx first, then curl, and report which transport produced the document.

    The transport name reaches the record, so provenance can say how a page was fetched instead of
    implying every page came through the same client.
    """
    curl_runner = kwargs.pop("curl_runner", None)
    page = fetch_html_page(url, **kwargs)  # type: ignore[arg-type]
    if page is not None:
        return page[0], page[1], HTTPX_TRANSPORT
    fetched = fetch_with_curl(
        url,
        runner=curl_runner,
        **{
            key: value
            for key, value in kwargs.items()
            if key in {"host_validator", "max_bytes", "timeout_seconds"}
        },
    )  # type: ignore[arg-type]
    if fetched is None:
        return None
    return fetched[0], fetched[1], CURL_TRANSPORT


def fetch_html_page(
    url: str,
    *,
    timeout_seconds: float = 20.0,
    max_bytes: int = 5_000_000,
    transport: httpx.BaseTransport | None = None,
    host_validator: Callable[[str], bool] = _public_host,
    fetch_profile: str = "http",
    browser_fetch: Callable[..., object] | None = None,
    curl_runner: Callable[[list[str], int], bytes] | None = None,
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
    if fetch_profile == "browser":
        # #528: some publishers refuse any plain HTTP client; the browser profile is declared per source.
        verdict, page = _browser_page(
            current,
            timeout_seconds=timeout_seconds,
            max_bytes=max_bytes,
            host_validator=host_validator,
            browser_fetch=browser_fetch,
        )
        if verdict == "ok":
            return page
        if verdict == "refused":
            # The browser answered and the answer was a refusal or an unsafe redirect: a plain HTTP
            # retry would either fail the same way or follow a redirect the validator just rejected.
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
                if response.status_code == 403 and fetch_profile == "curl":
                    response.close()
                    return fetch_with_curl(
                        current,
                        max_bytes=max_bytes,
                        timeout_seconds=timeout_seconds,
                        host_validator=host_validator,
                        runner=curl_runner,
                    )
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


def _browser_page(
    url: str,
    *,
    timeout_seconds: float,
    max_bytes: int,
    host_validator: Callable[[str], bool],
    browser_fetch: Callable[..., object] | None,
) -> tuple[str, tuple[str, str] | None]:
    """Fetch through the Firefox bridge, validating both ends of the journey.

    The verdict matters: `unavailable` means the host cannot run a browser and the caller should fall back
    to plain HTTP; `refused` means the browser answered and the answer was a 4xx or an unsafe redirect, so a
    plain retry would either fail identically or follow a hop the validator just rejected.
    """
    from . import browser_fetch as bridge

    if not host_validator(url):
        return "refused", None
    fetch = browser_fetch or bridge.firefox_fetch
    page = fetch(url, max_bytes=max_bytes, timeout=max(20.0, timeout_seconds))
    error = str(getattr(page, "error", "") or "")
    if error:
        if any(marker in error.lower() for marker in ("certificate", "sec_error_", "ssl_error_")):
            return "refused", None
        return "unavailable", None
    status = getattr(page, "status", None)
    if not isinstance(status, int) or status >= 400:
        return "refused", None
    final_url = str(getattr(page, "final_url", url) or url)
    if not host_validator(final_url):
        return "refused", None
    html = str(getattr(page, "html", "") or "")
    if not html or len(html.encode("utf-8")) > max_bytes:
        return "refused", None
    return "ok", (canonicalize_source_url(final_url), html)


def _build_child(
    *,
    current: str,
    original: str,
    parent: CanonicalRecord,
    body: bytes,
    content_type: str,
    encoding: str,
    collection_id: str,
    arena: str,
    text_only: bool,
    max_bytes: int,
    collection_method: str,
    diagnostics: dict[str, str | int | float] | None = None,
) -> WebFetchOutcome:
    """Turn fetched bytes into a canonical WEB child.

    Shared by the plain HTTP path and the browser path so the two cannot drift in what a record contains;
    `collection_method` is the only thing the transport decides.
    """
    text = ""
    title = None
    published_at = None
    author = ""
    media: list[MediaReference] = []
    diagnostics = diagnostics or {"byte_length": len(body), "replacement_count": 0}
    if content_type == "application/pdf":
        media.append(MediaReference(kind="pdf", url=current, media_index=0))
    else:
        decoded, diagnostics = _decode_text_body(body, encoding or "utf-8", max_bytes=max_bytes)
        if decoded is None:
            diagnostics["http_content_type"] = content_type
            return WebFetchOutcome(current, None, "binary_body_rejected", diagnostics=diagnostics)
        if "html" in content_type:
            title = _title(decoded)
            published_at = _published(decoded, url=current)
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
        collection_method=collection_method,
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
    fetch_profile: str = "http",
    browser_fetch: Callable[..., object] | None = None,
    curl_runner: Callable[[list[str], int], bytes] | None = None,
) -> WebFetchOutcome:
    """Fetch one public HTTP(S) target and map it to a canonical WEB child record."""
    current = canonicalize_source_url(url)
    if urlsplit(current).scheme not in {"http", "https"}:
        return WebFetchOutcome(current, None, "unsupported_scheme")

    if fetch_profile == "browser":
        verdict, page = _browser_page(
            current,
            timeout_seconds=timeout_seconds,
            max_bytes=max_bytes,
            host_validator=host_validator,
            browser_fetch=browser_fetch,
        )
        if verdict == "ok" and page is not None:
            final_url, html = page
            return _build_child(
                current=final_url,
                original=current,
                parent=parent,
                body=html.encode("utf-8"),
                content_type="text/html",
                encoding="utf-8",
                collection_id=collection_id,
                arena=arena,
                text_only=text_only,
                max_bytes=max_bytes,
                collection_method="browser",
            )
        if verdict == "refused":
            return WebFetchOutcome(current, None, "browser_refused")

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
        if exc.response.status_code == 403 and fetch_profile == "curl":
            page = fetch_with_curl(
                current,
                max_bytes=max_bytes,
                timeout_seconds=timeout_seconds,
                host_validator=host_validator,
                runner=curl_runner,
            )
            if page is not None:
                final_url, html = page
                return _build_child(
                    current=final_url,
                    original=original,
                    parent=parent,
                    body=html.encode("utf-8"),
                    content_type="text/html",
                    encoding="utf-8",
                    collection_id=collection_id,
                    arena=arena,
                    text_only=text_only,
                    max_bytes=max_bytes,
                    collection_method=CURL_TRANSPORT,
                )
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

    return _build_child(
        current=current,
        original=original,
        parent=parent,
        body=body,
        content_type=content_type,
        encoding=response.encoding or "utf-8",
        collection_id=collection_id,
        arena=arena,
        text_only=text_only,
        max_bytes=max_bytes,
        collection_method="http",
    )
