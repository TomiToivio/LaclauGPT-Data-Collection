"""A Firefox fetch path for publishers whose WAF refuses a plain HTTP client (issue #528).

Four of the newly deployed #508 sources never produced a record: `aflcio.org`, `left.eu` and
`theideasletter.org` answer `403` to the collector's `httpx` client and `sanders.senate.gov` answers
`403` even to a browser. Sending a browser `User-Agent` through `curl` does not help either — the sites
are fingerprinting the TLS stack, not reading the header. A real Firefox gets `200` from the first three.

So this is not a header tweak; it is a second transport, used only where a source declares it. Three
properties matter:

* **Opt-in per source.** `fetch_profile = "browser"` in the manifest row. Nothing silently starts
  launching a browser for ordinary feeds.
* **The bridge is a subprocess, not an import.** The collector's own environment does not need Playwright;
  any interpreter that has `playwright` and a Firefox build can serve as the bridge, named explicitly by
  `LACLAUGPT_BROWSER_PYTHON`. A missing bridge is reported, never assumed.
* **A browser is not a licence to fetch anywhere.** The same public-host validation and size limit apply,
  and the final URL after redirects is re-validated before the HTML is accepted.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass

FIREFOX_UA = "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0"
DEFAULT_TIMEOUT = 45.0
DEFAULT_MAX_BYTES = 5_000_000

#: Runs under an interpreter that has Playwright; talks JSON over stdin/stdout so the collector never
#: imports (or depends on) Playwright itself.
_HELPER = r"""
import json, sys
request = json.load(sys.stdin)
try:
    from playwright.sync_api import sync_playwright
except Exception as exc:  # noqa: BLE001
    print(json.dumps({"ok": False, "error": "playwright_unavailable: %s" % exc}))
    raise SystemExit(0)
with sync_playwright() as p:
    try:
        browser = p.firefox.launch(headless=request.get("headless", True))
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"ok": False, "error": "firefox_unavailable: %s" % str(exc)[:200]}))
        raise SystemExit(0)
    context = browser.new_context(
        user_agent=request["ua"], locale="en-US", viewport={"width": 1366, "height": 900}
    )
    if request.get("text_only"):
        context.route("**/*", lambda route: route.abort() if route.request.resource_type in {"image", "media", "font"} else route.continue_())
    page = context.new_page()
    try:
        response = page.goto(request["url"], wait_until="domcontentloaded",
                             timeout=int(request["timeout_ms"]))
        page.wait_for_timeout(int(request.get("settle_ms", 400)))
        html = page.content()
        print(json.dumps({
            "ok": True,
            "status": response.status if response is not None else None,
            "final_url": page.url,
            "html": html[: int(request.get("max_chars", 5_000_000))],
            "title": (page.title() or "")[:200],
        }))
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"ok": False, "error": "%s: %s" % (type(exc).__name__, str(exc)[:200])}))
    finally:
        browser.close()
"""


@dataclass(slots=True)
class BrowserPage:
    status: int | None
    final_url: str
    html: str
    title: str = ""
    error: str = ""

    @property
    def ok(self) -> bool:
        return not self.error and self.status is not None and self.status < 400


def bridge_pythons(explicit: str | None = None) -> list[str]:
    """Interpreters that might carry Playwright, most specific first."""
    candidates: list[str] = []
    for candidate in (
        explicit,
        os.environ.get("LACLAUGPT_BROWSER_PYTHON"),
        sys.executable,
        shutil.which("python3") or "",
    ):
        if candidate and candidate not in candidates:
            candidates.append(candidate)
    return candidates


def firefox_fetch(
    url: str,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    max_bytes: int = DEFAULT_MAX_BYTES,
    headless: bool = True,
    text_only: bool = False,
    python: str | None = None,
    runner: Callable[..., subprocess.CompletedProcess] | None = None,
) -> BrowserPage:
    """Fetch a page with a real Firefox; returns a result instead of raising.

    `error` distinguishes the two failure kinds an operator must act on differently:
    `firefox_unavailable` (fix the host) and `http:403` (the publisher refuses even a browser).
    """
    request = json.dumps(
        {
            "url": url,
            "ua": FIREFOX_UA,
            "timeout_ms": int(timeout * 1000),
            "max_chars": max_bytes,
            "headless": headless,
            "text_only": text_only,
        }
    )
    run = runner or subprocess.run
    last_error = "no_interpreter"
    for candidate in bridge_pythons(python):
        try:
            completed = run(
                [candidate, "-c", _HELPER],
                input=request,
                capture_output=True,
                text=True,
                timeout=timeout + 20,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            last_error = f"bridge_failed: {type(exc).__name__}"
            continue
        payload = _parse_payload(completed.stdout)
        if payload is None:
            last_error = f"bad_bridge_output: {(completed.stderr or '')[:120]}"
            continue
        if not payload.get("ok"):
            error = str(payload.get("error") or "unknown_error")
            if error.startswith(("playwright_unavailable", "firefox_unavailable")):
                last_error = error
                continue  # another interpreter may have the browser
            return BrowserPage(status=None, final_url=url, html="", error=error)
        status = payload.get("status")
        return BrowserPage(
            status=int(status) if isinstance(status, int) else None,
            final_url=str(payload.get("final_url") or url),
            html=str(payload.get("html") or "")[:max_bytes],
            title=str(payload.get("title") or ""),
        )
    return BrowserPage(status=None, final_url=url, html="", error=last_error)


def _parse_payload(stdout: str | None) -> dict | None:
    for line in reversed((stdout or "").strip().splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            return payload
    return None


def browser_fetch_available(*, python: str | None = None) -> Sequence[str]:
    """Which interpreters to try, for a status report — does not launch anything."""
    return bridge_pythons(python)
