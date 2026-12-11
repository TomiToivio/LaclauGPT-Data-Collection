"""A roster-defined study must not grow with authors it never declared (#614).

On 2026-12-07 the FI27 capture backend wrote **100 X posts by OpenAI** — an AI26
account — into ``fi27__records``, because the study tag comes from the backend that
receives the capture rather than from the author's study membership. The browser
posts every X response the page makes, and X keeps polling a timeline for the
account the single-page app last loaded, so this is a standing condition, not a
one-session accident.

``collection_policy.drop_unattributed_x`` makes the refusal the study's own
decision: a post whose author is outside the roster is counted and its raw payload
is still preserved, but it never becomes a canonical record. It is off by default,
because a discovery-term study (AI26) wants an out-of-roster author marked rather
than dropped — the frame there is the terms, not a roster.
"""

from __future__ import annotations

import copy
import json
import threading
from pathlib import Path
from typing import Any

from laclaugpt_data_collection.capture_server import Handler
from laclaugpt_data_collection.store import CollectionStore
from laclaugpt_data_collection.study import load_config
from tests.fixtures import x_synthetic as fx

PAGE = "https://x.com/home"
API = "https://api.x.com/graphql/abc/UserOriginalsTimeline"


def _study(tmp_path: Path, *, drop: bool, handles: tuple[str, ...] = ("SuomenEduskunta",)):
    path = tmp_path / "study.yaml"
    listed = ", ".join(handles)
    path.write_text(
        "study: fi27\n"
        "window: {start: 2026-01-01, end: 2030-12-31}\n"
        "platforms:\n"
        "  x: {enabled: true}\n"
        "groups:\n"
        "  - id: fi27_institutions\n"
        "    name: Eduskunta\n"
        "    arena: parliamentary\n"
        "    accounts:\n"
        f"      x: [{listed}]\n"
        "collection_policy:\n"
        f"  drop_unattributed_x: {'true' if drop else 'false'}\n"
        "expected_candidates: 0\n",
        encoding="utf-8",
    )
    return load_config(path)


class _Server:
    """The slice of CaptureServer that the capture path touches, without a socket."""

    def __init__(self, cfg, root: Path, project_id: str = "fi27") -> None:
        self.cfg = cfg
        self.store = CollectionStore(root / "collection")
        self.stats = {
            "captures": 0,
            "posts": 0,
            "errors": 0,
            "skipped": 0,
            "web_children": 0,
            "web_fetch_errors": 0,
            "media_captures": 0,
            "media_linked": 0,
            "media_rejected": 0,
            "media_immediate_submitted": 0,
            "x_unattributed": 0,
            "x_unattributed_dropped": 0,
        }
        self.run_id = "test-run"
        self.project_id = project_id
        self.collection_id = project_id
        self.machine = "test"
        self.lock = threading.RLock()
        self.capture_media_inline = False


def _timeline(author: str) -> dict[str, Any]:
    """The synthetic timeline with its single post re-authored. No real platform data."""
    payload = copy.deepcopy(fx.TIMELINE)
    tweet = payload["data"]["user"]["result"]["timeline_v2"]["timeline"]["instructions"][0][
        "entries"
    ][0]["content"]["itemContent"]["tweet_results"]["result"]
    tweet["core"]["user_results"]["result"]["core"]["screen_name"] = author
    return payload


def _capture(server: _Server, payload: dict[str, Any], *, page: str = PAGE) -> int:
    handler = Handler.__new__(Handler)
    handler.server = server  # type: ignore[attr-defined]
    return handler._process_capture(
        {
            "platform": "x",
            "api_url": API,
            "platform_url": page,
            "captured_at": "2026-12-07T09:30:00Z",
            "body": json.dumps(payload),
        }
    )


def _raw_files(root: Path) -> list[Path]:
    return [p for p in (root / "collection" / "raw").rglob("*") if p.is_file()]


def test_the_gate_is_off_by_default(tmp_path) -> None:
    assert _study(tmp_path, drop=False).drop_unattributed_x is False


def test_a_study_can_require_declared_authors_only(tmp_path) -> None:
    assert _study(tmp_path, drop=True).drop_unattributed_x is True


def test_an_out_of_roster_author_never_becomes_a_record(tmp_path) -> None:
    server = _Server(_study(tmp_path, drop=True), tmp_path)
    written = _capture(server, _timeline("OpenAI"))

    assert written == 0
    assert server.store.seen_count("x") == 0, "an undeclared author must not enter the stratum"
    assert server.stats["x_unattributed"] == 1, "the capture is still reported as unattributed"
    assert server.stats["x_unattributed_dropped"] == 1
    assert server.stats["posts"] == 0


def test_the_refused_capture_keeps_its_raw_payload_for_audit(tmp_path) -> None:
    server = _Server(_study(tmp_path, drop=True), tmp_path)
    _capture(server, _timeline("OpenAI"))

    raw = _raw_files(tmp_path)
    assert raw, "dropping the record must not drop the evidence it was seen"
    body = "".join(p.read_text(encoding="utf-8") for p in raw)
    assert "OpenAI" in body


def test_a_declared_author_is_still_persisted(tmp_path) -> None:
    server = _Server(_study(tmp_path, drop=True), tmp_path)
    written = _capture(server, _timeline("SuomenEduskunta"))

    assert written == 1
    assert server.store.seen_count("x") == 1
    assert server.stats["x_unattributed_dropped"] == 0
    assert server.stats["x_unattributed"] == 0


def test_a_declared_author_counts_even_when_the_page_is_the_home_timeline(tmp_path) -> None:
    """#494: the author decides attribution, not the page the browser sat on."""
    server = _Server(_study(tmp_path, drop=True), tmp_path)
    written = _capture(server, _timeline("SuomenEduskunta"), page="https://x.com/home")

    assert written == 1
    assert server.stats["x_unattributed_dropped"] == 0


def test_without_the_gate_an_out_of_roster_author_is_still_kept(tmp_path) -> None:
    """AI26's discovery-term frame keeps out-of-roster authors, marked rather than lost."""
    server = _Server(_study(tmp_path, drop=False), tmp_path)
    written = _capture(server, _timeline("SomeStranger"))

    assert written == 1
    assert server.store.seen_count("x") == 1
    assert server.stats["x_unattributed"] == 1
    assert server.stats["x_unattributed_dropped"] == 0
