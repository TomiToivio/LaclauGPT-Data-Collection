"""curl fallback transport for publishers that block on client fingerprint (#528).

Synthetic only: the runner is injected, so nothing here touches the network. The cases are the ones that
decide whether a fallback is safe — it must be bounded exactly like the primary transport, it must not
widen what may be fetched, and it must report which transport produced the document.
"""

from __future__ import annotations

import httpx
import pytest

from laclaugpt_data_collection import web_fetch
from laclaugpt_data_collection.models import NormalizedRecord
from laclaugpt_data_collection.web_fetch import (
    CURL_TRANSPORT,
    HTTPX_TRANSPORT,
    fetch_html_page,
    fetch_html_page_with_transport,
    fetch_web_child,
    fetch_with_curl,
)


@pytest.fixture(autouse=True)
def synthetic_dns(monkeypatch):
    # All HTTP and curl responses are injected. Never require public DNS.
    monkeypatch.setattr(web_fetch.socket, "getaddrinfo", lambda *a: [(0, 0, 0, "", ("93.184.216.34", 0))])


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
        "https://example.org/page", curl_runner=lambda c, m: _curl(), host_validator=lambda _: True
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


def test_production_curl_profile_discovery_and_child():
    transport = httpx.MockTransport(lambda request: httpx.Response(403))
    calls = []

    def curl(command, max_bytes):
        calls.append(command)
        return _curl()

    kwargs = dict(transport=transport, fetch_profile="curl", curl_runner=curl)
    url = "https://example.org/page"
    assert fetch_html_page(url, **kwargs) == (url, HTML.decode())
    parent = NormalizedRecord(document_id=url, platform="web", source_url=url, text="", raw_payload={})
    outcome = fetch_web_child(url, parent, arena="elites", text_only=True, **kwargs)
    assert outcome.record is not None
    assert outcome.record.source.collection_method == CURL_TRANSPORT
    assert outcome.record.source.raw_metadata["arena"] == "elites"
    assert len(calls) == 2
    assert all("--location" not in command and "--insecure" not in command for command in calls)
    assert all("--max-filesize" in command for command in calls)


def test_curl_redirect_checked_before_request():
    calls = []

    def curl(command, max_bytes):
        calls.append(command[-1])
        return _curl(status=302) + b"|http://127.0.0.1/admin"

    assert fetch_with_curl("https://example.org/page", runner=curl) is None
    assert calls == ["https://example.org/page"]


def test_curl_redirect_to_private_https_is_not_requested():
    calls = []

    def curl(command, max_bytes):
        calls.append(command[-1])
        return _curl(status=302) + b"|https://127.0.0.1/admin"

    assert fetch_with_curl("https://example.org/page", runner=curl,
                           host_validator=lambda url: "127.0.0.1" not in url) is None
    assert calls == ["https://example.org/page"]


def test_curl_not_invoked_for_tls_failure():
    def fail(request):
        raise httpx.ConnectError("CERTIFICATE_VERIFY_FAILED", request=request)

    def curl(*args):
        pytest.fail("TLS errors must not invoke fallback")

    assert fetch_html_page("https://example.org/page", fetch_profile="curl",
                           transport=httpx.MockTransport(fail), curl_runner=curl) is None


@pytest.mark.parametrize("target", ["http://example.org/plain", "https://127.0.0.1/secret"])
def test_redirect_is_validated_before_next_request(target):
    calls = []

    def runner(command, max_bytes):
        calls.append(command)
        return MARKER + f"302|text/html|https://example.org/page|{target}".encode()

    assert fetch_with_curl("https://example.org/page", runner=runner,
                           host_validator=lambda u: "127.0.0.1" not in u) is None
    assert len(calls) == 1
    assert "--location" not in calls[0]
    assert "--max-filesize" in calls[0]
    assert "--insecure" not in calls[0]


def test_declared_curl_profile_creates_canonical_child(monkeypatch):
    parent = NormalizedRecord(source_url="https://example.org", platform="web", text="")
    monkeypatch.setattr(web_fetch, "fetch_with_curl", lambda *a, **kw:
                        ("https://example.org/page", HTML.decode()))
    result = web_fetch.fetch_web_child(
        "https://example.org/page", parent, fetch_profile="curl",
        host_validator=lambda _: True,
        transport=httpx.MockTransport(lambda _: httpx.Response(403)),
        text_only=True,
    )
    assert result.record is not None
    assert result.record.source.collection_method == "curl"
    assert "Ministeri" in result.record.content.text


def test_curl_profile_does_not_retry_certificate_failure(monkeypatch):
    calls = []
    parent = NormalizedRecord(source_url="https://example.org", platform="web", text="")
    monkeypatch.setattr(web_fetch, "fetch_with_curl", lambda *a, **kw: calls.append(a))

    def tls_error(request):
        raise httpx.ConnectError("certificate verify failed: self-signed certificate", request=request)

    result = web_fetch.fetch_web_child(
        "https://example.org/page", parent, fetch_profile="curl",
        host_validator=lambda _: True, transport=httpx.MockTransport(tls_error),
    )
    assert result.record is None
    assert not calls


def test_curl_profile_applies_to_discovery(monkeypatch):
    monkeypatch.setattr(web_fetch, "fetch_with_curl", lambda *a, **kw:
                        ("https://example.org/page", HTML.decode()))
    result = web_fetch.fetch_html_page(
        "https://example.org/page", fetch_profile="curl",
        host_validator=lambda _: True,
        transport=httpx.MockTransport(lambda _: httpx.Response(403)),
    )
    assert result == ("https://example.org/page", HTML.decode())


def test_success_status_does_not_make_challenge_page_collectable():
    assert fetch_with_curl(
        "https://example.org/page", host_validator=lambda _: True,
        runner=lambda c, m: _curl(body=b"<title>Just a moment...</title>"),
    ) is None
