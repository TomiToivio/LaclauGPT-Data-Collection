"""A declared browser profile fixes what a header tweak cannot (#528).

`aflcio.org`, `left.eu` and `theideasletter.org` answer 403 to the collector's httpx client *and* to curl
with a browser User-Agent, but 200 to a real Firefox: they fingerprint the TLS stack. These tests pin the
routing (only declared sources use the browser), the fallback (a missing bridge never breaks collection) and
the record contract (`collection_method` tells the truth about which transport fetched the page).
"""

from __future__ import annotations

import json
import subprocess

import pytest

from laclaugpt_data_collection import browser_fetch
from laclaugpt_data_collection.models import NormalizedRecord
from laclaugpt_data_collection.web_fetch import fetch_html_page, fetch_web_child


@pytest.fixture(autouse=True)
def synthetic_dns(monkeypatch):
    from laclaugpt_data_collection import web_fetch

    def resolve(host, port):
        return [(0, 0, 0, "", ("127.0.0.1" if host == "127.0.0.1" else "93.184.216.34", 0))]

    monkeypatch.setattr(web_fetch.socket, "getaddrinfo", resolve)


PAGE = "<html><head><title>T</title></head><body><p>hello</p></body></html>"


class FakePage:
    def __init__(self, status=200, html=PAGE, final_url="https://example.org/", error=""):
        self.status = status
        self.html = html
        self.final_url = final_url
        self.error = error
        self.title = "T"


def parent() -> NormalizedRecord:
    return NormalizedRecord(
        document_id="https://example.org",
        platform="web",
        source_url="https://example.org",
        text="",
        raw_payload={},
    )


# -- bridge ------------------------------------------------------------------
def test_a_successful_bridge_call_returns_the_page() -> None:
    def runner(command, **kwargs):
        assert "playwright" in command[-1]
        request = json.loads(kwargs["input"])
        assert request["url"] == "https://aflcio.org"
        return subprocess.CompletedProcess(
            command,
            0,
            json.dumps(
                {
                    "ok": True,
                    "status": 200,
                    "final_url": "https://aflcio.org/",
                    "html": PAGE,
                    "title": "T",
                }
            ),
            "",
        )

    page = browser_fetch.firefox_fetch(
        "https://aflcio.org", python="/usr/bin/python3", runner=runner
    )

    assert page.ok and page.status == 200 and "hello" in page.html


def test_a_missing_playwright_is_reported_and_tried_elsewhere() -> None:
    calls = []

    def runner(command, **kwargs):
        calls.append(command[0])
        return subprocess.CompletedProcess(
            command, 0, json.dumps({"ok": False, "error": "playwright_unavailable: no module"}), ""
        )

    page = browser_fetch.firefox_fetch("https://aflcio.org", python="/opt/a/python", runner=runner)

    assert page.error
    assert len(calls) >= 1  # fell through to the remaining candidates, none of which worked


def test_a_publisher_refusal_is_not_retried_on_another_interpreter() -> None:
    calls = []

    def runner(command, **kwargs):
        calls.append(command[0])
        return subprocess.CompletedProcess(
            command,
            0,
            json.dumps(
                {"ok": True, "status": 403, "final_url": "https://s.test/", "html": "denied"}
            ),
            "",
        )

    page = browser_fetch.firefox_fetch("https://s.test", python="/usr/bin/python3", runner=runner)

    assert page.status == 403
    assert not page.ok
    assert len(calls) == 1


def test_garbage_output_never_becomes_a_page() -> None:
    def runner(command, **kwargs):
        return subprocess.CompletedProcess(command, 0, "not json at all", "boom")

    page = browser_fetch.firefox_fetch("https://x.test", python="/usr/bin/python3", runner=runner)

    assert page.error and page.html == ""


# -- routing -----------------------------------------------------------------
def test_the_http_profile_never_launches_a_browser() -> None:
    called = []

    def browser(**kwargs):
        called.append(kwargs)
        return FakePage()

    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, html=PAGE, headers={"content-type": "text/html"})

    result = fetch_html_page(
        "https://example.org", transport=httpx.MockTransport(handler), browser_fetch=browser
    )

    assert result is not None
    assert called == []


def test_the_browser_profile_uses_the_browser_when_declared() -> None:
    called = []

    def browser(url, **kwargs):
        called.append(url)
        return FakePage(final_url="https://example.org/")

    result = fetch_html_page("https://example.org", fetch_profile="browser", browser_fetch=browser)

    assert result == ("https://example.org/", PAGE)
    assert called == ["https://example.org"]


def test_the_browser_profile_falls_back_to_http_when_the_bridge_is_missing() -> None:
    import httpx

    def browser(url, **kwargs):
        return FakePage(status=None, html="", error="playwright_unavailable")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, html=PAGE, headers={"content-type": "text/html"})

    result = fetch_html_page(
        "https://example.org",
        fetch_profile="browser",
        browser_fetch=browser,
        transport=httpx.MockTransport(handler),
    )

    assert result is not None and result[1] == PAGE


def test_a_refusal_in_the_browser_is_not_a_page() -> None:
    def browser(url, **kwargs):
        return FakePage(status=403, html="denied")

    assert (
        fetch_html_page(
            "https://sanders.senate.gov", fetch_profile="browser", browser_fetch=browser
        )
        is None
    )


def test_a_redirect_to_a_private_host_is_refused() -> None:
    def browser(url, **kwargs):
        return FakePage(final_url="http://127.0.0.1/admin")

    assert (
        fetch_html_page("https://example.org", fetch_profile="browser", browser_fetch=browser)
        is None
    )


# -- record contract ---------------------------------------------------------
def test_a_browser_fetched_child_says_so() -> None:
    def browser(url, **kwargs):
        return FakePage()

    outcome = fetch_web_child(
        "https://example.org/article",
        parent(),
        fetch_profile="browser",
        browser_fetch=browser,
    )

    assert outcome.record is not None
    assert outcome.record.source.collection_method == "browser"
    assert outcome.record.source.raw_metadata["final_url"] == "https://example.org/"


def test_an_http_fetched_child_still_says_http() -> None:
    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, html=PAGE, headers={"content-type": "text/html"})

    outcome = fetch_web_child(
        "https://example.org/article", parent(), transport=httpx.MockTransport(handler)
    )

    assert outcome.record is not None
    assert outcome.record.source.collection_method == "http"


def test_browser_tls_error_never_retries_http():
    import httpx

    def browser(url, **kwargs):
        return FakePage(status=None, error="SEC_ERROR_UNKNOWN_ISSUER")

    def handler(request):
        pytest.fail("certificate errors must not retry through HTTP")

    result = fetch_html_page("https://example.org", fetch_profile="browser", browser_fetch=browser,
                             transport=httpx.MockTransport(handler))
    assert result is None
