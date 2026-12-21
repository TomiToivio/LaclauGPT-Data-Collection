"""Local HTTP capture backend for the LaclauGPT Firefox extension.

The extension captures public platform API response bodies and POSTs them to
this localhost service. The backend validates the study window, parses
platform payloads, normalizes records and persists raw plus canonical output.

Normal CI can also exercise ``capture_to_record`` directly without sockets.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import struct
import subprocess
import threading
from datetime import date, datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import __version__
from .attribution import match_account
from .capture import BrowserCapture
from .collectors.platforms import PARSERS, tiktok_extras
from .config import Settings
from .ethnography_session import (
    EthnographySession,
    SessionHoldError,
    SessionState,
    Target,
    new_session,
)
from .ethnography_session import (
    Observation as EthnographyObservation,
)
from .field_reports import FieldReport, compute_report_id
from .immediate_media import ImmediateMediaQueue
from .media import CaptureTimeMediaHandoff, is_tiktok_media_host
from .models import CanonicalRecord, CollectionProvenance, MediaReference, NormalizedRecord
from .normalize import normalise
from .publisher_capture import publisher_record, publisher_rows
from .store import CollectionStore, utc_stamp
from .study import StudyConfig, load_config
from .web_fetch import external_urls_for_record, fetch_web_child

COLLECTOR_VERSION = f"laclaugpt-data-collection-{__version__}"
_git_commit_cache: str | None = None


def capture_to_record(capture: BrowserCapture) -> NormalizedRecord:
    """Convert a simple page-capture envelope into the canonical record adapter."""
    document_id = capture.post_id or f"capture::{capture.capture_id}"
    media = [
        MediaReference(kind="unknown", url=url, media_index=index)
        for index, url in enumerate(capture.media_urls)
    ]
    return NormalizedRecord(
        document_id=document_id,
        platform=capture.platform.lower(),
        author=capture.author,
        # The capture envelope carries no source publication time: browser/firefox/capture.js
        # only ever sends `captured_at`. So the source publication time is left explicitly
        # unset rather than filled from the capture clock, which is what
        # `realtime.source_publication_time()` requires — collection/fetch timestamps are
        # intentionally excluded, and a missing source time must stay explicit instead of
        # being silently replaced. The capture clock is real collection metadata and belongs
        # in `collected_at`, which interchange/kg/rag/phase0_mongo consumers read.
        collected_at=capture.captured_at,
        # Issue #607: the envelope is the boundary that observed how the page was acquired, so its
        # method travels with the record. The schema default is empty, and the fallback here is the
        # contract default rather than a guess about the platform.
        collection_method=capture.collection_method,
        source_url=capture.source_url,
        text=capture.text,
        media_references=media,
        raw_payload=capture.model_dump(mode="json"),
        raw_content_type="application/json",
        collection_provenance=CollectionProvenance(
            captured_at=capture.captured_at,
            capture_id=capture.capture_id,
            module="browser/firefox",
            visited_url=capture.source_url,
            api_url=capture.api_url,
            transformations=["browser-capture-envelope", "capture-to-canonical-record"],
        ),
    )


def git_commit(repo: Path | None = None) -> str:
    """Best-effort collector build provenance (empty outside a git checkout)."""
    global _git_commit_cache
    if _git_commit_cache is None:
        cwd = repo or Path.cwd()
        try:
            _git_commit_cache = subprocess.run(
                ["git", "rev-parse", "--short", "HEAD"],
                cwd=cwd,
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            ).stdout.strip()
        except Exception:  # noqa: BLE001
            _git_commit_cache = ""
    return _git_commit_cache


def _complete_media_response(status_code: int, content_range: str, byte_size: int) -> bool:
    """Accept only complete successful responses, never unassembled range fragments."""
    if status_code == 200:
        return byte_size > 0
    if status_code != 206:
        return False
    match = re.fullmatch(r"bytes 0-(\d+)/(\d+)", content_range)
    return (
        match is not None
        and int(match.group(1)) + 1 == int(match.group(2))
        and byte_size == int(match.group(2))
    )


def _decode_platform_body(body: Any) -> Any:
    """Accept JSON objects/strings or common JSON response prefixes."""
    if isinstance(body, (dict, list)):
        return body
    if not isinstance(body, str):
        raise ValueError("capture body is not text or JSON")
    text = body.lstrip("\ufeff \t\r\n")
    if text.startswith("for (;;);"):
        text = text[len("for (;;);") :].lstrip()
    if text.startswith(")]}'"):
        text = text.split("\n", 1)[1] if "\n" in text else text[4:].lstrip(", \t\r\n")
    return json.loads(text)


def observed_handle(platform: str, platform_url: str) -> str:
    """The page handle a capture came from, even when no study account declares it (#503).

    A capture of a timeline nobody declared still knows whose page it was. Recording that handle is
    what lets a later audit attribute the post to a declared account instead of reporting the handle
    as "never" while its posts sit in the store. It is deliberately *not* treated as a declared
    source: the record keeps ``account="unattributed"`` and gains ``attribution="observed_only"``.
    """
    segments = [s for s in urlsplit(platform_url).path.split("/") if s]
    if not segments:
        return ""
    # x.com/<handle> and x.com/@<handle> are the same account; the reserved prefixes are not handles.
    first = segments[0].lstrip("@")
    reserved = {
        "i",
        "home",
        "explore",
        "search",
        "hashtag",
        "settings",
        "notifications",
        "messages",
    }
    if platform == "x" and (first.casefold() in reserved or len(segments) < 1):
        return ""
    return first


def author_account_row(
    record: dict[str, Any],
    platform: str,
    resolve: Callable[[str, str], dict[str, Any] | None],
) -> dict[str, Any] | None:
    """Attribute a capture by the post's author, not by the page the browser happened to be on.

    Browsing a home timeline captures posts from many accounts while `platform_url` stays `/home`,
    which is where declared accounts used to lose their attribution and every post landed in the
    unattributed bucket (#503, #494).
    """
    author = str(record.get("source", {}).get("author") or "").lstrip("@")
    return resolve(platform, f"https://x.com/{author}") if author else None


def capture_meta_for_account(account_row: dict[str, Any] | None) -> dict[str, str]:
    """The capture-envelope fields the study config declares for an account.

    Issue #336: the config maps every handle to an arena, but only the composed
    ``name:handle`` string used to be carried forward, so the actor→arena
    relation was discarded exactly when the record was created. Returning the
    declared fields separately keeps the mapping authoritative -- nothing here is
    inferred, and a row that declares nothing contributes nothing.
    """
    if not account_row:
        return {}
    fields: dict[str, str] = {}
    arena = str(account_row.get("arena") or "").strip()
    if arena:
        fields["arena"] = arena
    group_id = str(account_row.get("group_id") or "").strip()
    if group_id:
        fields["group_id"] = group_id
    source_name = str(account_row.get("name") or "").strip()
    if source_name:
        fields["source_name"] = source_name
    return fields


def distributed_status(mirror: Any | None) -> dict[str, Any]:
    """What the capture mirror has actually done, or why it is not running.

    A capture backend that writes local JSONL while the mirror silently fails looks healthy from
    every counter it publishes: on 2026-10-28 this host served 146 captures and 0 records reached
    MongoDB because the Allas quota refused each raw object. ``last_error`` is the field that makes
    that distinguishable from an idle, working host.
    """
    if mirror is None:
        return {"enabled": False, "reason": "local-only profile: no distributed mirror"}
    return {
        "enabled": True,
        "synced_total": int(getattr(mirror, "synced_total", 0)),
        "rejected_total": int(getattr(mirror, "rejected_total", 0)),
        "last_error": str(getattr(mirror, "last_error", ""))[:300],
    }


def status_payload(server: Any) -> dict[str, Any]:
    mirror = getattr(server, "mirror", None)
    sink = getattr(mirror, "sink", None)
    objects = getattr(sink, "objects", None)
    return {
        "machine": getattr(server, "machine", ""),
        "object_store": "configured" if objects is not None else "disabled",
        "s3_bucket": sink.settings.s3_bucket if objects is not None else "",
        "collector": COLLECTOR_VERSION,
        "git_commit": git_commit(),
        "run_id": server.run_id,
        "study": server.cfg.study,
        "active": server.active(),
        "date": str(server.local_today()),
        "collection_id": getattr(server, "collection_id", ""),
        "ai26_tiktok_pilot": bool(getattr(server, "tiktok_pilot", False)),
        "media_capture_backend": (
            "s3" if getattr(getattr(server, "media_handoff", None), "backend", None) is not None
            and hasattr(getattr(server, "media_handoff", None).backend, "object_store")
            else "filesystem"
        ),
        "stats": dict(server.stats),
        "publisher_outcomes": dict(getattr(server, "publisher_outcomes", {})),
        "seen_total": server.store.seen_count(),
        "capture_media_inline": server.capture_media_inline,
        "capture_media_max_bytes": server.capture_media_max_bytes,
        "distributed": distributed_status(getattr(server, "mirror", None)),
    }


def _load_session_tokens() -> dict[str, dict[str, Any]]:
    """Short-lived, revocable researcher session tokens, supplied out of band (#772).

    ``LACLAUGPT_ETHNOGRAPHY_TOKENS`` is a JSON object mapping token -> grant
    (``project``, optional ``researcher``, optional ISO ``expires_at``,
    optional ``revoked``). Absent or malformed, the server simply has no
    grants and every session endpoint answers 403 — it never invents one.
    """
    raw = os.environ.get("LACLAUGPT_ETHNOGRAPHY_TOKENS", "").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {}
    if not isinstance(parsed, dict):
        return {}
    grants: dict[str, dict[str, Any]] = {}
    for token, grant in parsed.items():
        if not isinstance(token, str) or not token.strip() or not isinstance(grant, dict):
            continue
        normalised = dict(grant)
        expires = normalised.get("expires_at")
        if isinstance(expires, str):
            try:
                normalised["expires_at"] = datetime.fromisoformat(expires.replace("Z", "+00:00"))
            except ValueError:
                continue
        grants[token] = normalised
    return grants


class CaptureServer(ThreadingHTTPServer):
    """HTTP endpoints: /capture, /ping, /tour and /status."""

    def __init__(
        self,
        study_config: str,
        data_root: str,
        host: str = "127.0.0.1",
        port: int = 8765,
        project_id: str = "",
        capture_media_inline: bool = False,
        capture_media_immediate: bool = False,
        capture_media_max_bytes: int = 64 * 1024 * 1024,
        allow_bridge: bool = False,
        machine: str | None = None,
        media_backend: Any | None = None,
        collection_id: str = "",
    ) -> None:
        # Loopback is the contract; a WSL2 guest talking to a Windows browser is the one case where
        # the two loopbacks are different machines, and the operator has to ask for that explicitly.
        if host not in {"127.0.0.1", "localhost", "::1"} and not allow_bridge:
            raise ValueError(
                "Firefox local capture server must bind to localhost "
                "(set LACLAUGPT_BROWSER_ALLOW_BRIDGE=1 to bridge a WSL2 guest)"
            )
        self.cfg: StudyConfig = load_config(study_config)
        self.store = CollectionStore(data_root)
        self.collection_id = collection_id.strip() or project_id.strip()
        self.tiktok_pilot = False
        self.media_handoff = CaptureTimeMediaHandoff(self.store, backend=media_backend)
        self.capture_media_inline = capture_media_inline
        # #568: the cron media runner is recovery, not ingestion. When the pilot asks for it, a
        # detected video is downloaded now, while its signed URL is still the one the browser saw.
        self.capture_media_immediate = capture_media_immediate and capture_media_inline
        self.immediate_media = (
            ImmediateMediaQueue(self.store, workers=1, capacity=16,
                                on_failure=self._log_immediate_media_failure)
            if self.capture_media_immediate
            else None
        )
        self.capture_media_max_bytes = max(1, capture_media_max_bytes)
        # #378: set by ai26_browser.run_backend when a distributed mirror runs alongside this
        # server. None means the profile is local-only, which /status must say out loud rather
        # than leaving an operator to assume the captures are reaching the shared plane.
        self.mirror: Any | None = None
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
        self.run_id = utc_stamp()
        self.project_id = project_id.strip()
        self.publishers = publisher_rows(Settings(_env_file=None).ai26_source_inventory_path) if self.project_id == "ai26" else {}
        self.publisher_outcomes = {}
        # #772: researcher-driven sessions. A held session pauses the automated tour; nothing is
        # eligible for the collection handoff until a human field report is submitted. Tokens are
        # short-lived and revocable, supplied out of band (env JSON), never baked into the add-on.
        self.sessions: dict[str, EthnographySession] = {}
        self.session_handoffs: dict[str, str] = {}
        self.session_tokens: dict[str, dict[str, Any]] = _load_session_tokens()
        self.machine = machine if machine is not None else Settings(_env_file=None).machine
        self.lock = threading.RLock()
        self._tz = self._load_timezone(self.cfg.timezone)
        super().__init__((host, port), Handler)

    @staticmethod
    def _load_timezone(name: str):
        try:
            return ZoneInfo(name)
        except ZoneInfoNotFoundError:
            return timezone.utc

    def local_today(self):
        return datetime.now(self._tz).date()

    def active(self) -> bool:
        return self.cfg.in_window(self.local_today())

    def any_session_holds_tour(self) -> bool:
        """True while a researcher is driving: the tour must not navigate their tab (#772)."""
        return any(session.tour_paused for session in self.sessions.values())

    def session_token(self, token: str) -> dict[str, Any] | None:
        """Return the token grant when it is live (present, unrevoked, unexpired)."""
        grant = self.session_tokens.get(token or "")
        if grant is None or grant.get("revoked"):
            return None
        expires = grant.get("expires_at")
        if expires is not None and datetime.now(timezone.utc) > expires:
            return None
        return grant

    def tour_accounts(self) -> list[dict]:
        """Return one navigation row per configured account page URL."""
        if not self.active() or self.any_session_holds_tour():
            return []
        rows: list[dict] = []
        for account in self.cfg.accounts():
            templates = self.cfg.platform_urls.get(account["platform"], [])
            urls = [tpl.format(handle=account["handle"]) for tpl in templates] or [""]
            for url in urls:
                rows.append({**account, "url": url})
        for name, row in self.publishers.items():
            rows.append({"platform": "publisher", "name": name, "url": row["homepage"]})
        return rows


class Handler(BaseHTTPRequestHandler):
    server: CaptureServer  # type: ignore[assignment]

    def log_message(self, fmt, *args):
        del fmt, args

    def _json(self, code: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):  # noqa: N802
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()

    def do_POST(self):  # noqa: N802
        path = self.path.split("?", 1)[0]
        length = int(self.headers.get("Content-Length") or 0)
        if path.startswith("/ethnography/"):
            self._ethnography(path, length)
            return
        if path == "/media-capture":
            self._capture_media(length)
            return
        if path == "/publisher":
            origin = self.headers.get("Origin", "")
            if (self.headers.get("X-LaclauGPT-Publisher") != "1"
                    or (origin and not origin.startswith("moz-extension://"))
                    or not self.server.active()):
                self._json(403, {"error": "active Firefox collection required"})
                return
            if not 0 < length <= 1_500_000:
                self._json(413, {"error": "invalid capture length"})
                return
            try:
                data = json.loads(self.rfile.read(length))
                name = data["name"]
                row = self.server.publishers[name]
                outcome = data.get("outcome")
                with self.server.lock:
                    if outcome == "article":
                        record = publisher_record(row, data, self.server.machine)
                        payload = record.model_dump(mode="json")
                        from .language import stamp_language_status

                        stamp_language_status(payload)
                        inserted = self.server.store.upsert_post(payload, "")
                        self.server.stats["posts"] += int(inserted)
                        outcome = "stored" if inserted else "already_stored"
                    elif outcome not in {"access_constrained", "no_dated_article"}:
                        raise ValueError("unknown outcome")
                    self.server.publisher_outcomes[name] = outcome
                self._json(200, {"outcome": outcome})
            except (AttributeError, KeyError, TypeError, ValueError) as exc:
                self._json(400, {"error": str(exc)[:200]})
            except ImportError:
                self._json(500, {"error": "capture_failed"})
            return
        raw = self.rfile.read(length) if length else b"{}"

        if path == "/ping":
            self._json(
                200,
                {
                    "ok": True,
                    "collector": COLLECTOR_VERSION,
                    "active": self.server.active(),
                },
            )
            return
        if path != "/capture":
            self._json(404, {"error": "not found"})
            return
        if not self.server.active():
            with self.server.lock:
                self.server.stats["skipped"] += 1
            self._json(
                200,
                {
                    "ok": True,
                    "skipped": "outside study window",
                    "date": str(self.server.local_today()),
                },
            )
            return

        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._json(400, {"error": "bad json"})
            return

        platform = data.get("platform", "")
        if platform not in PARSERS and not platform.startswith("tiktok_"):
            self._json(400, {"error": f"unsupported platform: {platform!r}"})
            return

        with self.server.lock:
            self.server.stats["captures"] += 1
        try:
            new_posts = self._process_capture(data)
            self._json(
                200,
                {
                    "ok": True,
                    "new_posts": new_posts,
                    "posts_total": self.server.stats["posts"],
                },
            )
        except Exception as exc:  # noqa: BLE001
            with self.server.lock:
                self.server.stats["errors"] += 1
            self._json(500, {"error": str(exc)[:300]})

    def do_GET(self):  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/tour":
            cfg = self.server.cfg
            paused = self.server.any_session_holds_tour()
            self._json(
                200,
                {
                    "active": self.server.active(),
                    "paused": paused,
                    "date": str(self.server.local_today()),
                    "study": cfg.study,
                    "accounts": self.server.tour_accounts(),
                    "window": {"start": str(cfg.start), "end": str(cfg.end)},
                    "timezone": cfg.timezone,
                },
            )
        elif path == "/status":
            self._json(200, status_payload(self.server))
        elif path == "/ethnography/status":
            self._ethnography_status()
        else:
            self._json(404, {"error": "not found"})

    # -- researcher session endpoints (#772) ---------------------------------------------------
    MAX_ETHNOGRAPHY_BYTES = 262_144

    def _ethnography_status(self) -> None:
        query = urlsplit(self.path).query
        session_id = ""
        for part in query.split("&"):
            if part.startswith("session_id="):
                session_id = part.split("=", 1)[1]
        session = self.server.sessions.get(session_id)
        if session is None:
            self._json(404, {"error": "unknown session"})
            return
        self._json(
            200,
            {
                "session_id": session.session_id,
                "state": session.state.value,
                "tour_paused": session.tour_paused,
                "observations": len(session.observations),
                "duplicates_ignored": session.duplicates_ignored,
                "relevant": sum(1 for obs in session.observations if obs.relevant),
                "expires_at": session.expires_at.isoformat() if session.expires_at else None,
                "report_id": session.report_id,
                "released": session.released,
                "handoff_key": self.server.session_handoffs.get(session.session_id),
            },
        )

    def _ethnography(self, path: str, length: int) -> None:
        """Session lifecycle behind the existing capture interface and its authorization."""
        if not 0 < length <= self.MAX_ETHNOGRAPHY_BYTES:
            self._json(413, {"error": "invalid session payload length"})
            return
        token = self.headers.get("X-LaclauGPT-Session-Token", "")
        grant = self.server.session_token(token)
        if grant is None:
            self._json(403, {"error": "session token required"})
            return
        try:
            body = json.loads(self.rfile.read(length))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._json(400, {"error": "bad json"})
            return
        if not isinstance(body, dict):
            self._json(400, {"error": "body must be an object"})
            return
        try:
            with self.server.lock:
                payload = self._ethnography_action(path, body, grant)
        except SessionHoldError as exc:
            self._json(409, {"error": str(exc)[:300]})
            return
        except (KeyError, TypeError, ValueError) as exc:
            self._json(400, {"error": str(exc)[:300]})
            return
        self._json(200, payload)

    def _ethnography_action(self, path: str, body: dict[str, Any], grant: dict[str, Any]) -> dict[str, Any]:
        sessions = self.server.sessions
        if path == "/ethnography/session":
            project = str(body.get("project") or "")
            if project != grant.get("project"):
                raise SessionHoldError("token is not scoped to this project")
            session = new_session(
                session_id=body["session_id"],
                project=project,
                dataset=str(body.get("dataset") or ""),
                researcher=str(body.get("researcher") or ""),
                study=body["study"],
                ttl_hours=body.get("ttl_hours", 12.0),
            )
            sessions[session.session_id] = session
            return {
                "session_id": session.session_id,
                "state": session.state.value,
                "tour_paused": session.tour_paused,
                "expires_at": session.expires_at.isoformat() if session.expires_at else None,
            }

        session = sessions.get(str(body.get("session_id") or ""))
        if session is None or session.project != grant.get("project"):
            raise SessionHoldError("unknown session for this project")
        if session.expires_at is not None and datetime.now(timezone.utc) > session.expires_at:
            sessions[session.session_id] = session.expire()
            raise SessionHoldError("session expired")

        if path == "/ethnography/observation":
            if session.state is not SessionState.OPEN:
                raise SessionHoldError(f"capture is not legal in state {session.state.value!r}")
            observation = EthnographyObservation(
                observation_id=body["observation_id"],
                platform=body["platform"],
                source_url=body["source_url"],
                target=Target(**body["target"]),
                encounter_index=body["encounter_index"],
                encountered_at=body["encountered_at"],
                relevant=bool(body.get("relevant", False)),
            )
            updated = session.capture(observation)
            sessions[updated.session_id] = updated
            return {
                "session_id": updated.session_id,
                "state": updated.state.value,
                "observations": len(updated.observations),
                "duplicates_ignored": updated.duplicates_ignored,
            }

        if path == "/ethnography/stop":
            updated = session.stop()
            sessions[updated.session_id] = updated
            return {
                "session_id": updated.session_id,
                "state": updated.state.value,
                "observations": len(updated.observations),
                "tour_paused": updated.tour_paused,
            }

        if path == "/ethnography/discard":
            updated = session.discard(reason=str(body.get("reason") or "researcher discarded the session"))
            sessions[updated.session_id] = updated
            return {"session_id": updated.session_id, "state": updated.state.value, "released": False}

        if path == "/ethnography/report":
            report_body = dict(body["report"])
            if not report_body.get("report_id"):
                studies = report_body.get("studies") or [session.study]
                report_date = report_body["report_date"]
                if isinstance(report_date, str):
                    report_date = date.fromisoformat(report_date)
                report_body["report_id"] = compute_report_id(
                    task_id=report_body["task_id"],
                    report_date=report_date,
                    author_type=(report_body.get("author") or {}).get("type", "human"),
                    studies=studies,
                )
            report = FieldReport.model_validate(report_body)
            # A lost acknowledgement must retry to the same receipt, not a second release.
            if session.state is SessionState.SUBMITTED and session.report_id == report.report_id:
                return {
                    "session_id": session.session_id,
                    "state": session.state.value,
                    "report_id": session.report_id,
                    "handoff_key": self.server.session_handoffs.get(session.session_id),
                    "eligible_observations": len(session.eligible()),
                    "already_released": True,
                }
            updated = session.submit(report)
            decision = updated.release()
            sessions[updated.session_id] = updated
            self.server.session_handoffs[updated.session_id] = decision.handoff_key
            return {
                "session_id": updated.session_id,
                "state": updated.state.value,
                "report_id": updated.report_id,
                "handoff_key": decision.handoff_key,
                "eligible_observations": len(decision.observations),
                "already_released": decision.already_released,
            }

        raise ValueError(f"unknown ethnography action: {path!r}")

    def _capture_media(self, length: int) -> None:
        """Accept length-prefixed metadata plus browser-authorized media bytes."""
        if not self.server.capture_media_inline:
            self.close_connection = True
            self._json(404, {"error": "media capture disabled"})
            return
        maximum = self.server.capture_media_max_bytes + 65_540
        if length < 5 or length > maximum:
            self.close_connection = True
            with self.server.lock:
                self.server.stats["media_rejected"] += 1
            self._json(413, {"error": "media capture exceeds configured bound"})
            return
        raw = self.rfile.read(length)
        metadata_length = struct.unpack(">I", raw[:4])[0]
        if metadata_length < 2 or metadata_length > 65_536 or 4 + metadata_length >= len(raw):
            self._json(400, {"error": "bad media envelope"})
            return
        try:
            metadata = json.loads(raw[4 : 4 + metadata_length])
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._json(400, {"error": "bad media metadata"})
            return
        body = raw[4 + metadata_length :]
        status_code = int(metadata.get("status_code") or 0)
        content_range = str(metadata.get("content_range") or "")
        if not _complete_media_response(status_code, content_range, len(body)):
            self._json(422, {"error": "partial or unsuccessful media response"})
            return
        url = str(metadata.get("url") or "")
        # #178: the page the media request came from. TikTok's CDN answers from a URL the
        # page state never carries, so this is the only stable path back to the record.
        document_url = str(metadata.get("document_url") or "")[:2048]
        mime_type = str(metadata.get("mime_type") or "")
        host = (urlparse(url).hostname or "").casefold()
        if not is_tiktok_media_host(host) or not mime_type.casefold().startswith("video/"):
            self._json(400, {"error": "unsupported media origin or type"})
            return
        try:
            result = self.server.media_handoff.capture(url, body, mime_type, document_url)
        except Exception:  # noqa: BLE001 - never echo signed URLs or credentials
            with self.server.lock:
                self.server.stats["media_rejected"] += 1
            sink = getattr(getattr(self.server, "mirror", None), "sink", None)
            if sink is not None and hasattr(sink, "record_media_failure"):
                try:
                    sink.record_media_failure(
                        collection_id=getattr(self.server, "collection_id", ""),
                        url=url,
                        reason="media_upload_failed",
                    )
                except Exception:  # noqa: BLE001 - state reporting is best effort
                    pass
            self._json(503, {"error": "media upload failed; retry is safe"})
            return
        with self.server.lock:
            self.server.stats["media_captures"] += 1
            self.server.stats["media_linked"] += int(result["linked"])
        self._json(200, {"ok": True, **result})

    def _log_immediate_media_failure(self, job, reason: str) -> None:
        """A failed immediate download is normal (expired URL, transient 403); say so once."""
        print(
            f"[laclaugpt-collector] immediate media download failed: {job.media_key} ({reason})",
            flush=True,
        )

    def close(self) -> None:
        queue = getattr(self, "immediate_media", None)
        if queue is not None:
            queue.close()

    def _process_capture(self, data: dict[str, Any]) -> int:
        platform = data.get("platform", "")
        api_url = data.get("api_url", "")
        platform_url = data.get("platform_url", "") or api_url
        captured_at = data.get("captured_at", "") or datetime.now(timezone.utc).isoformat(
            timespec="seconds"
        )
        body = data.get("body")
        if body in (None, ""):
            return 0

        payload = _decode_platform_body(body)
        account_row = self._account_row(platform, platform_url)
        account = (
            f"{account_row['name']}:{account_row['handle']}"
            if account_row is not None
            else "unattributed"
        )
        # Issue #503: keep the capture, but say plainly that no declared account matched, and keep
        # the handle the browser was actually on, so an audit can name it without the corpus
        # claiming the study sampled it.
        unattributed = account_row is None and platform in {"x", "twitter"}
        # One helper decides what page the browser was on; both the provenance map and the record's
        # raw metadata use it, so the two never disagree.
        observed_page = observed_handle(platform, platform_url) if unattributed else ""
        meta = {
            "captured_at": captured_at,
            "collector_version": COLLECTOR_VERSION,
            "git_commit": git_commit(),
            "source_platform_url": platform_url,
            "source_url": api_url,
            "run_id": self.server.run_id,
            "study": self.server.cfg.study,
            "project_id": self.server.project_id,
            "collection_id": getattr(self.server, "collection_id", self.server.project_id),
            "account": account,
            "machine": self.server.machine,
        }
        # Issue #336: carry the study's own actor→arena mapping into the record.
        # Before this, a browser-captured X post recorded its author but not the
        # arena the config declares for that handle, so 100% of X records -- and
        # every external-link child that inherits their arena -- were blank, and
        # could not enter the paper's arena stratification at all.
        meta.update(capture_meta_for_account(account_row))
        if account_row is None:
            # Issue #503: keep what the capture observed, so the record can be attributed later
            # instead of disappearing into an anonymous bucket. Never counted as a declared source.
            observed = observed_page
            if observed:
                meta["observed_handle"] = observed
            meta["account_declared"] = False
            meta["attribution"] = "observed_only"
            if platform in {"x", "twitter"}:
                # The canonical marker the handoff reads. Kept alongside the richer flags above so
                # an eligibility check has one thing to test, whatever produced the record.
                meta["unattributed"] = True
        else:
            meta["account_declared"] = True

        with self.server.lock:
            raw_ref = self.server.store.append_raw(
                platform,
                {
                    "url": api_url,
                    "ts": captured_at,
                    "platform_url": platform_url,
                    "data": payload,
                },
            )
            new_posts = 0
            new_records: list[dict] = []
            records = self._records_for(platform, payload, api_url, platform_url, meta, raw_ref)
            if unattributed:
                # Use the existing canonical metadata map, not undeclared schema fields.
                for record in records:
                    metadata = record["source"]["raw_metadata"]
                    # A capture of a declared account's post is attributable even when the browser
                    # was on /home rather than on that account's profile: the author is in the
                    # payload, so the arena follows the author, not the page that happened to be
                    # open. Only a genuine miss keeps the unattributed marker (#503, #494).
                    author_row = author_account_row(record, platform, self._account_row)
                    if author_row is not None:
                        metadata.update(capture_meta_for_account(author_row))
                        metadata["account"] = f"{author_row['name']}:{author_row['handle']}"
                        metadata["account_declared"] = True
                        metadata["attribution"] = "author_match"
                        metadata.pop("unattributed", None)
                        continue
                    metadata["unattributed"] = True
                    if observed_page:
                        metadata["observed_handle"] = observed_page
                if any(r["source"]["raw_metadata"].get("unattributed") for r in records):
                    with self.server.lock:
                        self.server.stats["x_unattributed"] += 1
            if unattributed and self.server.cfg.drop_unattributed_x:
                # #614: a roster-defined study must not grow with authors it never declared.
                # The raw payload above is already preserved, so an out-of-frame capture stays
                # auditable and re-attributable; only the canonical row is refused. Records that
                # matched a declared author were cleared of `unattributed` above and are kept.
                kept: list[dict] = []
                dropped = 0
                for record in records:
                    if record["source"]["raw_metadata"].get("unattributed"):
                        dropped += 1
                        continue
                    kept.append(record)
                if dropped:
                    with self.server.lock:
                        self.server.stats["x_unattributed_dropped"] += dropped
                records = kept
            if getattr(self.server, "collection_id", "") == "ai26_parliamentary_multimodal":
                # Refuse out-of-roster authors even when the profile tab was declared.
                from .distributed_media_runner import parliamentary_record
                roster = {(row["platform"], row["handle"].lstrip("@").casefold())
                          for row in self.server.cfg.accounts()
                          if row.get("arena") == "parliamentary"}
                records = [record for record in records if parliamentary_record(record, roster)]
            for record in records:
                # Reconcile a media byte capture that arrived before this API payload
                # before writing the canonical row. Otherwise the row is persisted with
                # an empty object_ref and only a later media cycle can repair it.
                if getattr(self.server, "capture_media_inline", False):
                    self.server.stats["media_linked"] += self.server.media_handoff.register_record(
                        record
                    )
                # The upsert comes after the inline handoff: a media byte capture that arrived
                # before this payload is reconciled first, so the canonical row is written with
                # its object_ref rather than being repaired by a later media cycle.
                # #705: this path stores dicts, and nothing here stamped the language decision, so
                # browser-captured tiktok/instagram rows reached the sink with neither
                # language_status nor a reason. Stamp before the write: a record whose language is
                # unknown must say so, otherwise "no tag" and "never asked" are indistinguishable.
                from .language import stamp_language_status

                stamp_language_status(record)
                inserted = self.server.store.upsert_post(record, raw_ref)
                if getattr(self.server, "capture_media_inline", False):
                    queue = getattr(self.server, "immediate_media", None)
                    if queue is not None:
                        # Only references the store does not already hold are worth a download;
                        # the queue also de-duplicates, which covers repeated page loads.
                        accepted = queue.submit_record(record)
                        if accepted:
                            self.server.stats["media_immediate_submitted"] += accepted
                if inserted:
                    new_posts += 1
                    new_records.append(record)
            self.server.stats["posts"] += new_posts

        if (
            platform == "x"
            and not unattributed
            and new_records
            and self.server.cfg.fetch_external_links_as_web_sources
        ):
            self._fetch_web_children(new_records)
        return new_posts

    def _fetch_web_children(self, parent_records: list[dict]) -> None:
        """Fetch external X links after parent durability; failures stay non-fatal."""
        for payload in parent_records:
            try:
                parent = CanonicalRecord.model_validate(payload)
            except Exception:  # noqa: BLE001
                continue
            arena = str(parent.source.raw_metadata.get("arena") or "")
            for url in external_urls_for_record(parent):
                outcome = fetch_web_child(
                    url,
                    parent,
                    collection_id=self.server.cfg.study,
                    arena=arena,
                )
                if outcome.record is None:
                    with self.server.lock:
                        self.server.stats["web_fetch_errors"] += 1
                    if self.server.cfg.link_fetch_failure_blocks_parent:
                        raise RuntimeError(f"WEB child fetch failed for {url}: {outcome.error}")
                    continue
                from .language import stamp_language_status

                child = outcome.record.model_dump(mode="json")
                stamp_language_status(child)
                with self.server.lock:
                    if self.server.store.upsert_post(child, ""):
                        self.server.stats["web_children"] += 1

    def _records_for(
        self,
        platform: str,
        payload: Any,
        api_url: str,
        platform_url: str,
        meta: dict[str, Any],
        raw_ref: str,
    ) -> list[dict]:
        records: list[dict] = []
        if platform.startswith("tiktok_"):
            kind = platform.removeprefix("tiktok_")
            source_url = api_url if kind in api_url else f"api/{kind}/list/"
            for raw_item in tiktok_extras.capture(payload, platform_url, source_url):
                mapped = tiktok_extras.map_item(raw_item, meta)
                mapped["record_kind"] = kind
                record = tiktok_extras.to_record(mapped)
                if record is None:
                    continue
                record.source.raw_ref = raw_ref
                # Issue #607: the capture server observed how this payload arrived, and the
                # tiktok path builds its record without the normalise() adapter, so it would
                # otherwise stay blank while the neighbouring platform path was stamped.
                if not record.source.collection_method:
                    record.source.collection_method = "browser-extension"
                record.raw_capture.ref = raw_ref
                record.raw_capture.payload = raw_item
                record.raw_capture.content_type = "application/json"
                record.raw_capture.captured_at = str(meta.get("captured_at") or "") or None
                record.raw_capture.metadata["preservation"] = "exact-item-plus-full-response-ref"
                record.refresh_human_readable()
                records.append(record.model_dump(mode="json"))
            return records

        parser = PARSERS[platform]
        for item in parser.capture(payload, platform_url, api_url):
            mapped = parser.map_item(item, meta)
            record = normalise(
                platform,
                mapped,
                metadata=meta,
                raw_ref=raw_ref,
                raw_payload=item,
                # The extension forwarded this payload; that is the observed acquisition method,
                # not an inference from the platform name.
                collection_method="browser-extension",
            )
            records.append(record.model_dump(mode="json"))
        return records

    def _account_row(self, platform: str, platform_url: str) -> dict[str, Any] | None:
        """Resolve the configured source row through the shared attribution lookup."""
        row = match_account(self.server.cfg.accounts(), platform, platform_url)
        return dict(row) if row is not None else None

    def _account_for(self, platform: str, platform_url: str) -> str:
        row = self._account_row(platform, platform_url)
        if row is None:
            return "unattributed"
        return f"{row['name']}:{row['handle']}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="laclaugpt-capture-server")
    parser.add_argument(
        "--study-config", required=True, help="study YAML configuration (ignored local file)"
    )
    parser.add_argument("--data-root", required=True, help="persistent collection data root")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--capture-media-inline", action="store_true")
    parser.add_argument("--capture-media-max-bytes", type=int, default=64 * 1024 * 1024)
    args = parser.parse_args(argv)
    server = CaptureServer(
        args.study_config,
        args.data_root,
        host=args.host,
        port=args.port,
        capture_media_inline=args.capture_media_inline,
        capture_media_max_bytes=args.capture_media_max_bytes,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.store.write_manifest(
            {
                "study": server.cfg.study,
                "collector_version": COLLECTOR_VERSION,
                "git_commit": git_commit(),
                "run_id": server.run_id,
                "stats": dict(server.stats),
                "seen_total": server.store.seen_count(),
                "missing_candidates": server.cfg.missing_candidates(),
                "window": {"start": str(server.cfg.start), "end": str(server.cfg.end)},
                "timezone": server.cfg.timezone,
                "run_finished": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
        )
        server.store.close()
        server.server_close()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
