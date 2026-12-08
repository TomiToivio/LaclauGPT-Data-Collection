"""AI26 Firefox runtime using the shared localhost collector and distributed storage.

Firefox talks only to a loopback capture server. Canonical JSONL is retained
locally as a recovery/debug fallback and mirrored continuously to the configured
MongoDB/Redis/S3 (CSC Allas) backends. Media downloading is intentionally kept
out of the interactive browser request path and is run separately, normally by
cron.
"""
from __future__ import annotations

import argparse
import json
import os
import threading
from pathlib import Path
from typing import Any

from .capture_server import CaptureServer
from .config import Settings
from .distributed_capture import DistributedCaptureSink, HollowRecordError
from .distributed_media_runner import MediaRunLockedError, S3MediaBackend, run_distributed_media
from .storage.remote import S3ObjectStore
from .store import utc_stamp
from .study import load_config

PROJECT_ID = "ai26"
_LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def _ensure_ai26_study(study_config: str | Path) -> str:
    cfg = load_config(study_config)
    study = str(cfg.study)
    token = study.casefold().replace("_", "-").replace(" ", "-")
    if token != "ai26" and not token.startswith("ai26-"):
        raise ValueError(f"AI26 runtime refuses non-AI26 study config: study={study!r}")
    return study


def _ai26_settings(*, env_file: str | Path | None = None) -> Settings:
    """Load AI26 settings without reading an ambient dotenv by default."""
    settings = Settings(_env_file=env_file)
    if settings.project_id in {"", "default"}:
        settings.project_id = PROJECT_ID
    if settings.project_id != PROJECT_ID:
        raise ValueError(
            f"LACLAUGPT_PROJECT_ID must be {PROJECT_ID!r} for AI26, "
            f"got {settings.project_id!r}"
        )
    legacy_database = os.environ.get("AI26_MONGO_DATABASE", "").strip()
    if legacy_database and "LACLAUGPT_MONGODB_DATABASE" not in os.environ:
        settings.mongodb_database = legacy_database
    if not settings.run_id:
        settings.run_id = f"ai26-browser-{utc_stamp()}"
    return settings


def _text_browser_settings() -> Settings:
    """Keep AI26 browser raw JSON in MongoDB without requiring Allas."""
    settings = _ai26_settings()
    settings.object_backend = "filesystem"
    settings.capture_media_inline = False
    return settings


def _pilot_local_media(settings: Settings) -> bool:
    """True only when the bounded pilot was explicitly told to keep bytes on local disk.

    Both halves are required: `#653`'s named flag and a filesystem object backend. Either
    alone keeps the distributed Allas requirement, so a stray flag cannot move research
    video off the approved store.
    """
    return settings.object_backend == "filesystem" and bool(
        settings.ai26_tiktok_pilot_local_media
    )


def _media_backend(settings: Settings) -> Any | None:
    """Choose where captured bytes are archived.

    ``None`` means ``CaptureTimeMediaHandoff``'s own filesystem backend under the data
    root — the localhost smoke test. The distributed pilot gets the existing Allas/S3
    adapter. Before #178 wired this, the validated local-media flag never reached the
    backend, so every capture-time upload was still attempted against a quota-blocked
    bucket and answered 503 (inert escape hatch).
    """
    if not settings.ai26_tiktok_pilot or _pilot_local_media(settings):
        return None
    return S3MediaBackend(
        S3ObjectStore(
            bucket=settings.s3_bucket,
            endpoint_url=settings.effective_s3_endpoint,
            region_name=settings.s3_region,
            access_key_id=settings.effective_s3_access_key,
            secret_access_key=settings.effective_s3_secret_key,
            prefix=f"{settings.s3_prefix_root}/{settings.project_id}",
            signature_version=settings.s3_signature_version,
            addressing_style=settings.s3_addressing_style,
        )
    )


def _browser_settings() -> Settings:
    """Resolve the normal text-only profile or the explicit TikTok media pilot.

    #450 made AI26 text-only.  #568 is a bounded exception, so the default path
    must not become multimodal just because an operator has S3 credentials in the
    environment.  The pilot has to be named and complete: MongoDB for canonical
    state, verified video bytes either in Allas or — with an explicit second flag
    for a localhost-only smoke test (#178, Allas quota #396) — on local disk, and
    inline browser media capture.
    """
    settings = _ai26_settings()
    settings.validate_parliamentary_media()
    if not settings.ai26_media_enabled:
        return _text_browser_settings()
    local_media = _pilot_local_media(settings)
    required: list[tuple[str, str]] = [("LACLAUGPT_MONGODB_URI", settings.mongodb_uri)]
    if not local_media:
        required += [
            ("LACLAUGPT_S3_BUCKET", settings.s3_bucket),
            ("LACLAUGPT_S3_ENDPOINT_URL", settings.effective_s3_endpoint),
        ]
    missing = [name for name, value in required if not str(value or "").strip()]
    if missing:
        raise ValueError(
            "AI26 TikTok pilot requires explicit distributed configuration: "
            + ", ".join(missing)
        )
    if settings.record_backend not in {"auto", "mongodb"}:
        raise ValueError("AI26 TikTok pilot requires the MongoDB record backend")
    if not local_media and settings.object_backend != "s3":
        raise ValueError(
            "AI26 TikTok pilot requires LACLAUGPT_OBJECT_BACKEND=s3; a localhost-only smoke "
            "test may instead set LACLAUGPT_AI26_TIKTOK_PILOT_LOCAL_MEDIA=true with "
            "LACLAUGPT_OBJECT_BACKEND=filesystem"
        )
    settings.capture_media_inline = settings.ai26_tiktok_pilot
    if settings.ai26_parliamentary_media:
        settings.capture_media_immediate = False
    return settings


class JsonlDistributedMirror:
    """Mirror newly appended canonical JSONL rows to the remote AI26 stack."""

    def __init__(
        self,
        settings: Settings,
        *,
        study_config: str | Path,
        data_root: str | Path,
        interval_seconds: float = 1.0,
        collection_id: str = "",
    ) -> None:
        self.settings = settings
        self.collection_id = collection_id.strip() or PROJECT_ID
        self.data_root = Path(data_root)
        self.normalized_dir = self.data_root / "normalized"
        self.state_path = self.data_root / ".ai26-distributed-offsets.json"
        self.interval_seconds = max(float(interval_seconds), 0.1)
        self.sink = DistributedCaptureSink(settings)
        self.sink.assert_private_config(study_config)
        self._offsets = self._load_offsets()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.last_error = ""
        self.synced_total = 0
        # #322: a refused row must be counted and named, never silently dropped and
        # never silently written. The mirror replays whatever JSONL is on disk, so a
        # backlog file of bare source URLs used to become a block of hollow records with
        # no `source_outcomes` of their own and no cycle claiming them.
        self.rejected_total = 0
        self.rejections: list[dict[str, str]] = []

    def _load_offsets(self) -> dict[str, int]:
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return {}
        if not isinstance(raw, dict):
            return {}
        offsets: dict[str, int] = {}
        for key, value in raw.items():
            try:
                offsets[str(key)] = max(int(value), 0)
            except (TypeError, ValueError):
                continue
        return offsets

    def _save_offsets(self) -> None:
        """Persist the mirror offsets, tolerating a filesystem that refuses the atomic rename.

        On the WSL/OneDrive research checkout ``Path.replace`` of a dot-temp file fails with
        ``FileNotFoundError`` (a sync agent moves or removes it between the write and the rename),
        which aborted every scan after the first synced row and left the offsets stale — so a
        restart replayed the whole JSONL and re-attempted ingests. A direct write is not atomic, but
        a truncated offsets file only costs a replay (the mirror is idempotent), while a failed scan
        loses the capture-to-shared-plane path entirely.
        """
        self.data_root.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self._offsets, indent=2, sort_keys=True) + "\n"
        tmp = self.state_path.with_suffix(self.state_path.suffix + ".tmp")
        try:
            tmp.write_text(payload, encoding="utf-8")
            tmp.replace(self.state_path)
        except OSError:
            self.state_path.write_text(payload, encoding="utf-8")

    def scan_once(self) -> dict[str, int]:
        scanned = synced = rejected = 0
        if not self.normalized_dir.is_dir():
            return {"scanned": 0, "synced": 0, "rejected": 0}

        for path in sorted(self.normalized_dir.glob("*.jsonl")):
            key = path.name
            size = path.stat().st_size
            offset = min(self._offsets.get(key, 0), size)
            with path.open("r", encoding="utf-8") as handle:
                handle.seek(offset)
                while True:
                    line_start = handle.tell()
                    line = handle.readline()
                    if not line:
                        break
                    if not line.endswith("\n"):
                        handle.seek(line_start)
                        break
                    if not line.strip():
                        self._offsets[key] = handle.tell()
                        continue
                    scanned += 1
                    record = json.loads(line)
                    if not isinstance(record, dict):
                        raise ValueError(f"canonical row is not an object: {path}:{line_start}")
                    collection_id = str(record.get("collection_id") or PROJECT_ID)
                    if collection_id not in {PROJECT_ID, self.collection_id}:
                        raise ValueError(
                            f"AI26 mirror refuses collection_id={collection_id!r} in {path.name}"
                        )
                    record["collection_id"] = collection_id
                    try:
                        self.sink.ingest(record)
                    except HollowRecordError as exc:
                        # Fail closed per row: the row is not persisted, the offset still
                        # advances (a legacy URL-only line must not wedge capture forever
                        # -- before this, one bad backlog line made every following
                        # `scan_once`, including the pre-bind replay, raise) and the
                        # refusal is recorded against its source file and URL.
                        rejected += 1
                        self.rejected_total += 1
                        self.rejections.append(
                            {
                                "source": path.name,
                                "line": str(line_start),
                                "source_url": exc.source_url,
                                "reason": exc.reason,
                            }
                        )
                        del self.rejections[:-50]
                        self._offsets[key] = handle.tell()
                        self._save_offsets()
                        continue
                    synced += 1
                    self.synced_total += 1
                    self._offsets[key] = handle.tell()
                    self._save_offsets()
        return {"scanned": scanned, "synced": synced, "rejected": rejected}

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.scan_once()
                self.last_error = ""
            except Exception as exc:  # noqa: BLE001
                self.last_error = str(exc)[:300]
            self._stop.wait(self.interval_seconds)

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(
            target=self._run,
            name="ai26-distributed-mirror",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=max(self.interval_seconds * 2, 2.0))
            self._thread = None


def startup_scan(mirror: Any) -> bool:
    """Replay the backlog before the port binds, without letting it block the capture path.

    The replay exists so a restart does not lose unsynced records. It must not become a startup
    dependency on the remote plane: on 2026-10-28 an exhausted Allas quota made the first replayed
    record raise ``ObjectStoreError``, and because that call was unguarded the whole backend exited
    and the Firefox capture path could not even listen. The failure belongs in ``last_error``, which
    ``/status`` reports, not in an exit.
    """
    try:
        mirror.scan_once()
    except Exception as exc:  # noqa: BLE001 - capture must start without the remote plane
        mirror.last_error = str(exc)[:300]
        print(f"distributed mirror startup replay failed (capture continues): {exc}", flush=True)
        return False
    return True


def _relay(port: int, target_host: str, target_port: int) -> None:
    """A TCP relay so a second documented port reaches the one real backend.

    The collector is study-profile specific: the comment in its `capture.js` says Brazil26 is 8765
    and AI26 is 8766, while a fresh install still defaults to 8765. Rather than run two servers over
    one state file, the backend can accept connections on both ports and forward one to the other.
    """
    import socket
    import threading

    def pump(source: socket.socket, sink: socket.socket) -> None:
        try:
            while chunk := source.recv(65536):
                sink.sendall(chunk)
        except OSError:
            pass
        finally:
            for sock in (source, sink):
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                sock.close()

    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", port))
    listener.listen(32)
    print(f"relaying 127.0.0.1:{port} -> {target_host}:{target_port}", flush=True)
    while True:
        try:
            client, _ = listener.accept()
        except OSError:
            return
        try:
            upstream = socket.create_connection((target_host, target_port), timeout=10)
        except OSError:
            client.close()
            continue
        threading.Thread(target=pump, args=(client, upstream), daemon=True).start()
        threading.Thread(target=pump, args=(upstream, client), daemon=True).start()


def run_backend(
    *,
    study_config: str,
    data_root: str,
    host: str,
    port: int,
    sync_interval: float,
    forward_ports: tuple[int, ...] = (),
) -> int:
    settings = _browser_settings()
    if host not in _LOOPBACK and not settings.browser_allow_bridge:
        raise ValueError(
            "AI26 browser backend must bind to localhost/loopback "
            "(set LACLAUGPT_BROWSER_ALLOW_BRIDGE=1 only to bridge a WSL2 guest to a Windows browser)"
        )
    study = _ensure_ai26_study(study_config)
    if settings.ai26_parliamentary_media:
        from .distributed_media_runner import parliamentary_roster
        parliamentary_roster(study_config)

    # #568: the video response is uploaded before the request returns, through the existing
    # S3/Allas adapter. #178's localhost hatch (#653) selects the handoff's own filesystem
    # backend instead, so the bounded test needs no Allas write.
    media_backend = _media_backend(settings)
    # #378: a host with no MongoDB/S3 credentials still has to be able to capture. Brazil26's
    # backend already degrades to local-only; AI26 used to construct the distributed sink
    # unconditionally and crashed at startup, which is why the Firefox path could not be
    # pointed at AI26 on this workstation. Local canonical JSONL + the configured local
    # record store remain the recovery source; the mirror is only added when the profile
    # actually requests distributed backends.
    mirror = _mirror_if_distributed(settings, study_config, data_root, sync_interval)
    remote: dict[str, Any] = (
        mirror.sink.smoke_check() if mirror is not None
        else {"status": "disabled", "reason": "local-only profile"}
    )
    print(
        json.dumps(
            {
                "status": "ready",
                "study": study,
                "project_id": settings.project_id,
                "backend": f"http://{host}:{port}",
                "remote": remote,
            },
            indent=2,
            sort_keys=True,
        ),
        flush=True,
    )

    if mirror is not None:
        startup_scan(mirror)
    server = CaptureServer(
        study_config,
        data_root,
        host=host,
        port=port,
        project_id=settings.project_id,
        machine=settings.machine,
        capture_media_inline=getattr(settings, "capture_media_inline", False),
        capture_media_immediate=getattr(settings, "capture_media_immediate", False),
        capture_media_max_bytes=getattr(settings, "capture_media_max_bytes", 64 * 1024 * 1024),
        allow_bridge=getattr(settings, "browser_allow_bridge", False),
        media_backend=media_backend,
        collection_id=settings.ai26_collection_id if settings.ai26_media_enabled else "",
    )
    server.tiktok_pilot = bool(settings.ai26_tiktok_pilot)
    # The hook is installed only for the distributed pilot.  It records the
    # verified Allas object and updates a canonical Mongo row that arrived first.
    if mirror is not None and settings.ai26_tiktok_pilot:
        server.media_handoff.on_captured = mirror.sink.link_captured_media
    # #378: /status reports what the mirror has done (or the error that stops it), so a host whose
    # captures never reach the shared plane cannot look healthy just because they are being written
    # to local JSONL.
    server.mirror = mirror
    if mirror is not None:
        mirror.start()
    for extra_port in forward_ports:
        threading.Thread(target=_relay, args=(extra_port, "127.0.0.1", port), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if mirror is not None:
            mirror.stop()
            try:
                mirror.scan_once()
            except Exception as exc:  # noqa: BLE001
                print(f"final distributed mirror failed: {exc}", flush=True)
        server.store.write_manifest(
            {
                "study": server.cfg.study,
                "project_id": settings.project_id,
                "run_id": settings.run_id,
                "stats": dict(server.stats),
                "seen_total": server.store.seen_count(),
                "distributed_synced_total": mirror.synced_total if mirror else 0,
                "distributed_rejected_total": mirror.rejected_total if mirror else 0,
                "distributed_last_rejections": mirror.rejections if mirror else [],
                "distributed_last_error": mirror.last_error if mirror else "",
            }
        )
        server.store.close()
        server.server_close()
    return 0


def _mirror_if_distributed(
    settings: Settings,
    study_config: str,
    data_root: str,
    interval_seconds: float,
) -> "JsonlDistributedMirror | None":
    """Build the distributed mirror only when this profile asks for one.

    Returning None is what lets the AI26 Firefox backend run on a workstation without
    MongoDB or Allas credentials, exactly as the Brazil26 backend does.
    """
    if not settings.distributed_requested:
        return None
    return JsonlDistributedMirror(
        settings,
        study_config=study_config,
        data_root=data_root,
        interval_seconds=interval_seconds,
        collection_id=settings.ai26_collection_id if settings.ai26_media_enabled else "",
    )


def run_check(*, study_config: str) -> int:
    study = _ensure_ai26_study(study_config)
    settings = _browser_settings()
    if not settings.mongodb_uri or settings.record_backend not in {"auto", "mongodb"}:
        raise ValueError("AI26 X capture requires the shared MongoDB record backend")
    try:
        sink = DistributedCaptureSink(settings)
        sink.assert_private_config(study_config)
        if not sink.records.ping():
            raise RuntimeError("MongoDB ping failed")
    except Exception as exc:
        raise RuntimeError(
            f"AI26 central MongoDB preflight failed ({type(exc).__name__}); check private configuration"
        ) from None
    result: dict[str, Any] = {
        "status": "ok",
        "study": study,
        "project_id": settings.project_id,
        **sink.smoke_check(),
    }
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


def run_media(
    *,
    study_config: str,
    data_root: str,
    workers: int,
    limit: int,
) -> int:
    _ensure_ai26_study(study_config)
    settings = _ai26_settings()
    settings.validate_parliamentary_media()
    result = run_distributed_media(
        settings,
        study_config=study_config,
        data_root=data_root,
        workers=workers,
        limit=limit,
        collection_id=settings.ai26_collection_id if settings.ai26_media_enabled else None,
        use_lock=True,
    )
    result["study"] = PROJECT_ID
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if int(result.get("failed", 0)) == 0 else 1


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m laclaugpt_data_collection.ai26_browser")
    sub = parser.add_subparsers(dest="command", required=True)

    backend = sub.add_parser("backend", help="run localhost Firefox capture with remote mirroring")
    backend.add_argument("--study-config", default=None)
    backend.add_argument("--data-root", required=True)
    backend.add_argument("--host", default="127.0.0.1")
    backend.add_argument("--port", type=int, default=8766)
    backend.add_argument("--sync-interval", type=float, default=1.0)
    backend.add_argument(
        "--forward-port",
        type=int,
        action="append",
        default=[],
        help="extra loopback port relayed to --port; the collector is profile-specific (8765 vs 8766)",
    )

    check = sub.add_parser("check", help="verify AI26 identity and remote control plane")
    check.add_argument("--study-config", default=None)

    media = sub.add_parser("media", help="download pending AI26 media to S3/Allas")
    media.add_argument("--study-config", default=None)
    media.add_argument("--data-root", required=True)
    media.add_argument("--workers", type=int, default=4)
    media.add_argument("--limit", type=int, default=100)
    return parser


def _study_config(value: str | None) -> str:
    if value:
        return value
    configured = os.environ.get("AI26_CONFIG", "").strip()
    if not configured:
        raise ValueError("AI26 study config is required via --study-config or AI26_CONFIG")
    return configured


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    study_config = _study_config(args.study_config)
    if args.command == "backend":
        return run_backend(
            study_config=study_config,
            data_root=args.data_root,
            host=args.host,
            port=args.port,
            sync_interval=args.sync_interval,
            forward_ports=tuple(args.forward_port),
        )
    if args.command == "check":
        return run_check(study_config=study_config)
    if args.command == "media":
        try:
            return run_media(
                study_config=study_config,
                data_root=args.data_root,
                workers=args.workers,
                limit=args.limit,
            )
        except MediaRunLockedError as exc:
            print(json.dumps({"status": "locked", "study": PROJECT_ID, "error": str(exc)}))
            return 75
    raise AssertionError(args.command)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
