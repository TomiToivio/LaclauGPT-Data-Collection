from __future__ import annotations

import gzip
import zlib

import httpx

from laclaugpt_data_collection.models import (
    CanonicalRecord,
    ContentSection,
    SourceSection,
)
from laclaugpt_data_collection.normalize import normalise
from laclaugpt_data_collection.web_fetch import external_urls_for_record, fetch_web_child


def _parent() -> CanonicalRecord:
    return CanonicalRecord(
        source_url="https://x.com/example/status/1",
        source=SourceSection(
            platform="x",
            source_type="post",
            created_at="2026-09-16T10:00:00Z",
            raw_metadata={"external_urls": ["https://example.org/article?utm_source=x"]},
        ),
        content=ContentSection(text="See https://example.org/article?utm_source=x"),
    )


def test_normalise_preserves_expanded_x_urls() -> None:
    record = normalise(
        "x",
        {
            "id": "123",
            "link": "https://x.com/example/status/123",
            "timestamp": "2026-09-16T10:00:00Z",
            "body": "source",
            "urls": "https://example.org/a,https://example.org/b",
        },
    )
    assert record.source.raw_metadata["external_urls"] == [
        "https://example.org/a",
        "https://example.org/b",
    ]


def test_external_urls_are_deduplicated_and_canonicalized() -> None:
    assert external_urls_for_record(_parent()) == ["https://example.org/article"]


def test_html_fetch_creates_web_child_with_parent_provenance() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == httpx.URL("https://example.org/article")
        return httpx.Response(
            200,
            headers={"content-type": "text/html; charset=utf-8"},
            text=(
                '<html><head><title>AI policy</title>'
                '<meta property="article:published_time" content="2026-09-15T12:00:00Z">'
                '</head><body><h1>AI policy</h1><p>Substantive source text.</p></body></html>'
            ),
        )

    outcome = fetch_web_child(
        "https://example.org/article",
        _parent(),
        collection_id="ai26",
        arena="elites",
        transport=httpx.MockTransport(handler),
        host_validator=lambda _url: True,
    )
    assert outcome.error == ""
    assert outcome.record is not None
    child = outcome.record
    assert child.source_url == "https://example.org/article"
    assert child.source.source_type == "WEB"
    assert child.source.parent_source_url == "https://x.com/example/status/1"
    assert child.source.created_at == "2026-09-15T12:00:00Z"
    assert child.source.raw_metadata["collection_id"] == "ai26"
    assert child.source.raw_metadata["arena"] == "elites"
    assert child.content.title == "AI policy"
    assert "Substantive source text" in child.content.text


def test_pdf_fetch_creates_first_class_document_reference() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF-test")

    outcome = fetch_web_child(
        "https://example.org/paper.pdf",
        _parent(),
        transport=httpx.MockTransport(handler),
        host_validator=lambda _url: True,
    )
    assert outcome.record is not None
    refs = outcome.record.content.media_references
    assert len(refs) == 1
    assert refs[0].kind == "pdf"
    assert refs[0].url == "https://example.org/paper.pdf"


def test_failed_fetch_returns_error_without_mutating_parent() -> None:
    parent = _parent()

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="unavailable")

    outcome = fetch_web_child(
        "https://example.org/down",
        parent,
        transport=httpx.MockTransport(handler),
        host_validator=lambda _url: True,
    )
    assert outcome.record is None
    assert outcome.error
    assert parent.source_url == "https://x.com/example/status/1"


def test_trailing_slash_redirect_is_followed_not_a_loop() -> None:
    """A site that redirects "/blog" -> "/blog/" must be followed, not treated
    as a loop (#205). Redirects are followed from the server's raw Location and
    only the final URL is canonicalized, so the trailing-slash hop resolves."""
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if request.url.path == "/blog":
            return httpx.Response(301, headers={"location": "/blog/"})
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text="<html><title>Blog</title><body>ok</body></html>",
        )

    outcome = fetch_web_child(
        "https://example.org/blog/",
        _parent(),
        transport=httpx.MockTransport(handler),
        host_validator=lambda _url: True,
    )
    assert outcome.error == ""
    assert outcome.record is not None
    # The seed canonicalizes to /blog; the server redirects to /blog/ which is a
    # 200, and the final canonical record identity is /blog again.
    assert outcome.record.source_url == "https://example.org/blog"
    assert calls == ["https://example.org/blog", "https://example.org/blog/"]


def test_genuine_redirect_loop_is_still_detected() -> None:
    """A real self-referential loop (raw URL A -> raw URL B -> raw URL A) is
    still caught rather than fetched forever."""
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if request.url.path == "/a":
            return httpx.Response(301, headers={"location": "/b"})
        return httpx.Response(301, headers={"location": "/a"})

    outcome = fetch_web_child(
        "https://example.org/a",
        _parent(),
        transport=httpx.MockTransport(handler),
        host_validator=lambda _url: True,
    )
    assert outcome.record is None
    assert outcome.error == "redirect_loop"
    assert calls == ["https://example.org/a", "https://example.org/b"]



def _mock_body(body: bytes, content_type: str = "text/html"):
    return fetch_web_child(
        "https://example.org/suspicious", _parent(),
        transport=httpx.MockTransport(lambda _request: httpx.Response(200, headers={"content-type": content_type}, content=body)),
        host_validator=lambda _url: True,
    )


def test_binary_gzip_under_html_is_never_stored_as_garbled_text() -> None:
    outcome = _mock_body(gzip.compress(b"\x00" * 50 + b"broken text" * 20))
    assert outcome.record is None
    assert outcome.error == "binary_body_rejected"
    assert outcome.diagnostics["compressed_magic"] == "gzip"
    assert outcome.diagnostics["http_content_type"] == "text/html"
    assert outcome.diagnostics["byte_length"] > 0


def test_zlib_magic_with_binary_payload_is_rejected() -> None:
    outcome = _mock_body(zlib.compress(b"\x00" * 100))
    assert outcome.error == "binary_body_rejected"
    assert outcome.diagnostics["compressed_magic"] == "zlib"


def test_mojibake_replacement_share_is_rejected() -> None:
    outcome = _mock_body(b"\xff" * 40 + b"valid" * 10)
    assert outcome.record is None
    assert outcome.error == "binary_body_rejected"
    assert outcome.diagnostics["replacement_share"] > 0.1


def test_valid_finnish_and_japanese_unicode_pass() -> None:
    for text in ("Hyvää päivää, yhteiskunta ja demokratia.", "日本語の文章、社会と民主主義。"):
        outcome = _mock_body(("<html><body>" + text + "</body></html>").encode("utf-8"))
        assert outcome.error == ""
        assert outcome.record is not None
        assert text in outcome.record.content.text
        assert outcome.record.source.raw_metadata["text_decode"]["replacement_count"] == 0


def test_ordinary_html_discovery_rejects_binary() -> None:
    from laclaugpt_data_collection.web_fetch import fetch_html_page
    page = fetch_html_page(
        "https://example.org/suspicious",
        transport=httpx.MockTransport(lambda _request: httpx.Response(200, headers={"content-type": "text/html"}, content=b"\xff" * 60)),
        host_validator=lambda _url: True,
    )
    assert page is None


def test_finnish_legislative_header_date_is_preserved_in_source() -> None:
    """A dated government proposal must not be discarded as an undated web page."""
    from laclaugpt_data_collection.web_fetch import fetch_web_child
    from laclaugpt_data_collection.handoff import build_handoff

    html = (
        "<html><title>HE 270/2026 vp</title><body>"
        "<h1>HE 270/2026 vp</h1><div>Julkaistu: 22.10.2026</div>"
        "<p>Hallituksen esitys eduskunnalle tekoälyn sääntelystä.</p></body></html>"
    )
    out = fetch_web_child(
        "https://www.finlex.fi/fi/esitykset/he/2026/20260270",
        _parent(), collection_id="ai26", arena="parliamentary", text_only=True,
        transport=httpx.MockTransport(lambda _request: httpx.Response(
            200, text=html, headers={"content-type": "text/html"})),
        host_validator=lambda _url: True,
    )
    assert out.record is not None
    assert out.record.source.created_at == "2026-10-22"
    assert build_handoff(out.record.model_dump(), project_id="ai26")["status"] == "ready"


def test_legislative_fallback_rejects_unlabelled_consideration_and_unrelated_domains() -> None:
    from laclaugpt_data_collection.web_fetch import _published

    dated_consideration = "<h1>HE 270/2026 vp</h1><p>Käsitelty 22.10.2026</p>"
    assert _published(dated_consideration, url="https://www.eduskunta.fi/fi/asia") is None
    assert _published("<p>Julkaistu: 22.10.2026</p>", url="https://example.org/page") is None
