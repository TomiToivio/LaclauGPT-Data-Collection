"""The AI26 TikTok media predicate must accept the responses TikTok actually sends (#656).

TikTok plays video through MSE: the `<video>` element holds a `blob:` URL and the file arrives as an
XHR/fetch, so its webRequest type is `xmlhttprequest`. The old predicate required `type === "media"`,
which never occurs on this platform, so the media branch was dead code — measured live during the
#178 pilot as `posts=4, media_captures=0` with `ai26__media` left at `status=pending, byte_size=0`.

These tests run the *shipped* function, extracted from `capture.js` and executed in Node against
stubbed `responseMime` / `responseHeader`, so a change to the predicate is tested rather than
described. If Node is unavailable the test skips, and the source assertions still apply.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CAPTURE = ROOT / "browser" / "firefox" / "capture.js"


def _extract_predicate() -> str:
    """Return the consts and function that make up the TikTok media predicate."""
    text = CAPTURE.read_text(encoding="utf-8")
    start = text.index("const TIKTOK_MEDIA_TYPES")
    head = text.index("function isTikTokMedia(", start)
    depth = 0
    for offset, char in enumerate(text[head:], start=head):
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[start : offset + 1]
    raise AssertionError("isTikTokMedia is not a closed function in capture.js")


def _run(cases: list[dict], *, enabled: bool = True) -> list[bool]:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed; the source assertions still cover the shape")
    harness = f"""
const inlineMediaEnabled = {str(enabled).lower()};
function responseHeader(details, name) {{
  const header = (details.responseHeaders || []).find(
    item => (item.name || "").toLowerCase() === name
  );
  return header ? header.value || "" : "";
}}
function responseMime(details) {{
  return responseHeader(details, "content-type").split(";", 1)[0].trim().toLowerCase();
}}
{_extract_predicate()}
const cases = {json.dumps(cases)};
process.stdout.write(JSON.stringify(cases.map(c => isTikTokMedia(c))));
"""
    done = subprocess.run(
        [node, "-e", harness], capture_output=True, text=True, timeout=60, check=False
    )
    assert done.returncode == 0, done.stderr[-800:]
    return json.loads(done.stdout)


def _request(**overrides) -> dict:
    """A whole-file TikTok video response as observed on the live player."""
    base = {
        "type": "xmlhttprequest",
        "statusCode": 200,
        "url": (
            "https://v16-webapp-prime.tiktok.com/video/tos/no1a/tos-no1a-ve-0068-no/"
            "osIzlQQI0PCQscmSAwi/?a=1988&mime_type=video_mp4"
        ),
        "responseHeaders": [{"name": "Content-Type", "value": "video/mp4"}],
    }
    base.update(overrides)
    return base


def test_the_response_type_tiktok_actually_uses_is_accepted():
    """The regression: an XHR carrying the whole MP4 is the video, and must be captured."""
    assert _run([_request()]) == [True]


def test_the_legacy_media_type_still_works():
    assert _run([_request(type="media")]) == [True]


def test_a_byte_range_is_not_the_video():
    """A 206 slice would be archived as though it were the whole video."""
    ranged = _request(
        statusCode=206,
        responseHeaders=[
            {"name": "Content-Type", "value": "video/mp4"},
            {"name": "Content-Range", "value": "bytes 0-1048575/16781305"},
        ],
    )
    assert _run([ranged]) == [False]


def test_a_segment_extension_is_rejected_even_on_a_200():
    assert _run([_request(url="https://v16.tiktokcdn-eu.com/video/tos/a/seg-1.m4s")]) == [False]


def test_only_whole_file_tiktok_urls_qualify():
    cases = [
        _request(url="https://v16.tiktokcdn-eu.com/obj/other/file"),
        _request(url="https://example.org/video/tos/no1a/x?a=1"),
        _request(
            url="https://v16.tiktokcdn-eu.com/video/tos/a/pic.jpg",
            responseHeaders=[{"name": "Content-Type", "value": "image/jpeg"}],
        ),
    ]
    assert _run(cases) == [False, False, False]


def test_nothing_is_captured_without_the_inline_media_opt_in():
    assert _run([_request()], enabled=False) == [False]


def test_the_source_keeps_the_documented_invariants():
    text = CAPTURE.read_text(encoding="utf-8")
    assert "TIKTOK_MEDIA_TYPES" in text and '"xmlhttprequest"' in text
    assert "content-range" in text.lower()
    assert "inlineMediaMaxBytes" in text, "the existing capture bound must stay in force"
    assert '"*://*.tiktokcdn-eu.com/*"' in text


def test_the_media_handoff_carries_the_page_the_request_came_from():
    # #178: the captured URL is *not* the URL any record holds (the CDN answers from a
    # different path than the signed play address), so the handoff has to say which page
    # the response belonged to. Without it the verified bytes can never reach the record.
    text = CAPTURE.read_text(encoding="utf-8")
    handoff = text[text.index("async function postMediaToBackend") :]
    handoff = handoff[: handoff.index("function listener")]
    assert "document_url" in handoff
    assert "details.documentUrl" in handoff
    assert "details.originUrl" in handoff
