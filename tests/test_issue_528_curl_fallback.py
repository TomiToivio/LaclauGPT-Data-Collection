"""curl fallback transport for publishers that block on client fingerprint (#528).

Synthetic only: the runner is injected, so nothing here touches the network. The cases are the ones that
decide whether a fallback is safe — it must be bounded exactly like the primary transport, it must not
widen what may be fetched, and it must report which transport produced the document.
"""

from __future__ import annotations

import pytest

from laclaugpt_data_collection import web_fetch
from laclaugpt_data_collection.web_fetch import (
    CURL_TRANSPORT,
    HTTPX_TRANSPORT,
    fetch_html_page_with_transport,
    fetch_with_curl,
)

MARKER = b"\n__LACLAUGPT_META__"
HTML = "<html><body><p>Ministeri kommentoi tekoälyä.</p></body></html>".encode()


def _curl(
    body: bytes = HTML,
    status: int = 200,
    ctype: str = "text/html; charset=utf-8",
    url: str = "https://example.org/page",
) -> bytes:
    return body + MARKER + f"{status}|{ctype}|{url}".encode()


def test_httpx_is_tried_first_and_its_transport_is_reported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    def fake_curl(command, max_bytes):  # pragma: no cover - must not run
        calls.append("curl")
        return _curl()

    monkeypatch.setattr(
        web_fetch, "fetch_html_page", lambda *a, **k: ("https://example.org/", "<html/>")
    )
    got = fetch_html_page_with_transport("https://example.org", curl_runner=fake_curl)
    assert got == ("https://example.org/", "<html/>", HTTPX_TRANSPORT)
    assert calls == [], "curl must not run when httpx already answered"


def test_a_refused_primary_falls_back_to_curl(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(web_fetch, "fetch_html_page", lambda *a, **k: None)
    got = fetch_html_page_with_transport(
        "https://example.org/page", curl_runner=lambda c, m: _curl()
    )
    assert got is not None
    final_url, html, transport = got
    assert transport == CURL_TRANSPORT
    assert final_url == "https://example.org/page"
    assert "Ministeri" in html


def test_a_403_from_curl_is_a_refusal_not_a_document() -> None:
    got = fetch_with_curl(
        "https://aflcio.org", runner=lambda c, m: _curl(status=403, body=b"forbidden")
    )
    assert got is None


def test_a_non_html_response_is_not_a_document() -> None:
    got = fetch_with_curl(
        "https://example.org/data.json", runner=lambda c, m: _curl(ctype="application/json")
    )
    assert got is None


def test_an_oversized_body_is_refused() -> None:
    big = b"x" * 2_000
    got = fetch_with_curl(
        "https://example.org/huge", max_bytes=1_000, runner=lambda c, m: _curl(body=big)
    )
    assert got is None


def test_the_host_validator_is_honoured_before_curl_runs() -> None:
    calls: list[str] = []

    def spy(command, max_bytes):
        calls.append(command[-1])
        return _curl()

    assert (
        fetch_with_curl("https://internal.example", host_validator=lambda url: False, runner=spy)
        is None
    )
    assert calls == [], "an invalid host must never reach the shell"


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://example.org/x", "not a url"])
def test_only_http_schemes_are_fetched(url: str) -> None:
    assert fetch_with_curl(url, runner=lambda c, m: _curl()) is None


def test_a_runner_failure_is_a_refusal_not_an_exception() -> None:
    def boom(command, max_bytes):
        raise OSError("curl missing")

    assert fetch_with_curl("https://example.org", runner=boom) is None


def test_malformed_curl_output_is_not_guessed_at() -> None:
    assert fetch_with_curl("https://example.org", runner=lambda c, m: HTML) is None
