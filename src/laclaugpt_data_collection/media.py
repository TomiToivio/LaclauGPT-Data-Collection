"""Source-agnostic multimodal media downloader.

Browser and non-browser collectors can hand canonical records to this module.
Download state is persisted through :class:`CollectionStore`, so short cron
runs are idempotent and failed assets can be retried without blocking others.
The local filesystem is the default backend; object storage can implement the
same small backend interface.
"""
from __future__ import annotations

import hashlib
import mimetypes
import os
import re
import threading
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from .store import CollectionStore

USER_AGENT = "Mozilla/5.0 (LaclauGPT collector; research)"
#: Statuses that end a media object's life in the queue. ``dead_letter`` is an object that failed
#: the bounded number of attempts below; without it a poison object was re-enqueued every cycle
#: forever (#338).
TERMINAL_MEDIA_STATUSES = {"completed", "ok", "downloaded", "access_restricted", "dead_letter"}

#: How many attempts a media object gets before it is dead-lettered. Small on purpose: the media
#: stage runs hourly, and an object that has failed three times at the source will not heal on the
#: fourth. ``LACLAUGPT_MEDIA_MAX_ATTEMPTS`` overrides it (issue #338).
DEFAULT_MAX_MEDIA_ATTEMPTS = 3
TIKTOK_MEDIA_HOST_SUFFIXES = ("tiktok.com", "tiktokcdn-eu.com")
#: A TikTok page that shows exactly one video. Only such a page may be used to attribute
#: captured file bytes to a record when the CDN answered from a URL the page never held.
_VIDEO_PAGE = re.compile(r"/video/\d+")


def is_tiktok_media_host(host: str) -> bool:
    """Return whether *host* is an explicitly supported TikTok media family."""
    normalized = host.rstrip(".").casefold()
    return any(
        normalized == suffix or normalized.endswith(f".{suffix}")
        for suffix in TIKTOK_MEDIA_HOST_SUFFIXES
    )


class MediaBackend:
    """Storage interface for local files, S3/Allas or another object store."""

    def save(self, key: str, data: bytes, mime_type: str) -> str:
        raise NotImplementedError

    def exists(self, key: str) -> bool:
        raise NotImplementedError


class FilesystemBackend(MediaBackend):
    def __init__(self, root: str | Path, reference_root: str | Path | None = None) -> None:
        self.root = Path(root)
        self.reference_root = Path(reference_root) if reference_root else self.root.parent
        self.root.mkdir(parents=True, exist_ok=True)

    def save(self, key: str, data: bytes, mime_type: str) -> str:
        del mime_type
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".part")
        temporary.write_bytes(data)
        temporary.replace(path)
        try:
            return path.relative_to(self.reference_root).as_posix()
        except ValueError:
            return str(path)

    def exists(self, key: str) -> bool:
        return (self.root / key).exists()


@dataclass(frozen=True)
class MediaJob:
    media_key: str
    collection_id: str
    platform: str
    source_id: str
    media_index: int
    kind: str
    url: str


class MediaDownloader:
    """Persistent queue worker with checksums, retries and collection isolation."""

    def __init__(
        self,
        store: CollectionStore,
        backend: MediaBackend | None = None,
        workers: int = 4,
        fetcher: Callable[[str], tuple[bytes, str]] | None = None,
        allowed_platforms: frozenset[str] | None = None,
        max_attempts: int | None = None,
    ) -> None:
        self.store = store
        # Issue #338: a bounded number of attempts, after which the object is dead-lettered with
        # its reason instead of being retried on every cycle. An explicit argument wins over the
        # environment, and the environment wins over the default.
        configured = max_attempts
        if configured is None:
            raw = os.environ.get("LACLAUGPT_MEDIA_MAX_ATTEMPTS", "").strip()
            configured = int(raw) if raw.isdigit() and int(raw) > 0 else DEFAULT_MAX_MEDIA_ATTEMPTS
        self.max_attempts = max(1, int(configured))
        self.backend = backend or FilesystemBackend(store.media_dir, store.root)
        self.workers = max(1, workers)
        self._fetcher = fetcher
        # Issue #233: when set, only media whose record platform is in this set
        # is enqueued. The Brazil26 deployment passes {"x","instagram","tiktok"}
        # so a queued job for a disabled family is skipped at the queue, not
        # downloaded and discarded later.
        self.allowed_platforms = (
            frozenset(p.strip().lower() for p in allowed_platforms)
            if allowed_platforms is not None
            else None
        )

    @staticmethod
    def _record_fields(record: dict) -> tuple[str, str, str, list[dict]]:
        source = record.get("source") or {}
        content = record.get("content") or {}
        native = record.get("source_native_ids") or {}
        provenance = record.get("provenance") or []
        platform = str(record.get("platform") or source.get("platform") or "source")
        source_id = str(
            record.get("source_url")
            or record.get("document_id")
            or native.get("document_id")
            or ""
        )
        if not source_id:
            raise ValueError("media record requires source_url or source-native identifier")
        collection_id = str(record.get("collection_id") or record.get("study") or "")
        if not collection_id and provenance and isinstance(provenance[-1], dict):
            latest = provenance[-1]
            metadata = latest.get("metadata") or {}
            collection_id = str(
                metadata.get("collection_id")
                or metadata.get("study")
                or latest.get("collection_id")
                or latest.get("study")
                or ""
            )
        collection_id = collection_id or "default"
        refs = record.get("media_references") or content.get("media_references") or []
        return collection_id, platform, source_id, list(refs)

    def enqueue_from_records(self, records: Iterable[dict]) -> list[MediaJob]:
        jobs: list[MediaJob] = []
        queued: set[str] = set()
        for record in records:
            collection_id, platform, source_id, refs = self._record_fields(record)
            if self.allowed_platforms is not None and platform.strip().lower() not in self.allowed_platforms:
                continue
            source_hash = hashlib.sha256(source_id.encode()).hexdigest()[:16]
            for position, ref in enumerate(refs):
                url = str(ref.get("url") or "")
                if not url:
                    continue
                media_index = int(ref.get("media_index", position))
                media_key = f"{collection_id}:{platform}:{source_hash}:{media_index}"
                if media_key in queued:
                    continue
                known = self.store.media_known(media_key)
                if known and (
                    known.get("status") in TERMINAL_MEDIA_STATUSES or known.get("terminal")
                ):
                    continue
                queued.add(media_key)
                jobs.append(MediaJob(
                    media_key=media_key,
                    collection_id=collection_id,
                    platform=platform,
                    source_id=source_id,
                    media_index=media_index,
                    kind=str(ref.get("kind") or "unknown"),
                    url=url,
                ))
        return jobs

    def run_queue(self, jobs: list[MediaJob]) -> list[dict]:
        results: list[dict] = []
        lock = threading.Lock()

        def work(job: MediaJob) -> None:
            outcome = self._download_one(job)
            with lock:
                results.append(outcome)

        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            list(pool.map(work, jobs))
        return results

    def _download_one(self, job: MediaJob) -> dict:
        # A browser capture may have completed after this job was queued.
        # Avoid replacing durable completed or access-restricted state.
        known = self.store.media_known(job.media_key)
        if known and (
            known.get("status") in TERMINAL_MEDIA_STATUSES or known.get("terminal")
        ):
            return {"media_key": job.media_key, "collection_id": job.collection_id,
                    "status": "skipped"}
        attempts = int((known or {}).get("attempts") or 0)
        if attempts >= self.max_attempts:
            # The queue should not have offered this job, but a stale in-memory job list or a
            # direct run_queue call can still reach here. Close it out instead of downloading.
            reason = str((known or {}).get("failure_reason") or "no reason recorded")
            self.store.record_media(
                job.media_key, job.platform, job.source_id, job.media_index, job.url,
                None, None, None, "", "dead_letter",
                f"{reason} (attempt {attempts}/{self.max_attempts})", None,
                attempts=attempts, terminal=True,
            )
            return {"media_key": job.media_key, "collection_id": job.collection_id,
                    "status": "dead_letter", "error": reason}
        # Persist queued/running state before network I/O. The collection id is
        # part of media_key, so simultaneous AI26/Brazil26 jobs never collide. The attempt
        # count is carried across the running write: an INSERT OR REPLACE would otherwise reset
        # it and the object would never reach its limit.
        self.store.record_media(
            job.media_key, job.platform, job.source_id, job.media_index, job.url,
            None, None, None, "", "running", None, None,
            attempts=attempts,
        )
        try:
            body, mime = self._fetch(job.url)
        except Exception as exc:  # noqa: BLE001
            status = exc.code if isinstance(exc, HTTPError) else None
            session_bound = (
                job.platform == "tiktok"
                and status in {401, 403}
                and is_tiktok_media_host(urlparse(job.url).hostname or "")
            )
            outcome_status = "access_restricted" if session_bound else "failed"
            # urllib errors may embed signed URLs or query parameters. Persist
            # only an HTTP code or exception class, never exception detail.
            reason = (
                f"HTTP {status}: access restricted" if session_bound
                else f"HTTP {status}" if status is not None
                else type(exc).__name__
            )
            attempts += 1
            # Issue #338: ``access_restricted`` is already terminal (a session-bound TikTok object
            # cannot be fetched again without the browser that captured it). Anything else gets a
            # bounded number of attempts and is then dead-lettered, so the cycle can report
            # attempted=0 instead of re-failing the same object every hour.
            exhausted = not session_bound and attempts >= self.max_attempts
            if exhausted:
                outcome_status = "dead_letter"
                reason = f"{reason} (attempt {attempts}/{self.max_attempts})"
            self.store.record_media(
                job.media_key, job.platform, job.source_id, job.media_index, job.url,
                None, None, None, "", outcome_status, reason, status,
                attempts=attempts, terminal=outcome_status == "dead_letter" or session_bound,
            )
            return {"media_key": job.media_key, "collection_id": job.collection_id,
                    "status": outcome_status, "error": reason,
                    "http_status": status, "attempts": attempts}

        mime = (mime or "application/octet-stream").split(";", 1)[0].strip()
        checksum = hashlib.sha256(body).hexdigest()
        extension = (mimetypes.guess_extension(mime) or "").replace(".jpe", ".jpg")
        collection_dir = hashlib.sha256(job.collection_id.encode()).hexdigest()[:10]
        filename = f"{collection_dir}/{job.platform}/{job.media_key.replace(':', '_')}{extension}"
        path = self.backend.save(filename, body, mime)
        self.store.record_media(
            job.media_key, job.platform, job.source_id, job.media_index, job.url,
            path, checksum, len(body), mime, "completed", None, 200,
            attempts=attempts + 1,
        )
        return {
            "media_key": job.media_key,
            "collection_id": job.collection_id,
            "status": "completed",
            "local_path": path,
            "sha256": checksum,
            "byte_size": len(body),
            "mime_type": mime,
            "http_status": 200,
        }

    def _fetch(self, url: str) -> tuple[bytes, str]:
        if self._fetcher is not None:
            return self._fetcher(url)
        request = Request(url, headers={"User-Agent": USER_AGENT})
        with urlopen(request, timeout=120) as response:
            return response.read(), response.headers.get("Content-Type", "application/octet-stream")


class CaptureTimeMediaHandoff:
    """Persist browser-authorized response bytes and reconcile canonical linkage."""

    def __init__(
        self,
        store: CollectionStore,
        backend: MediaBackend | None = None,
        on_captured: Callable[[MediaJob, dict], None] | None = None,
    ) -> None:
        self.store = store
        self.backend = backend or FilesystemBackend(store.media_dir, store.root)
        #: Optional distributed hook. It runs after the bytes are verified and the
        #: local reference is completed; it must never turn a successful upload into
        #: a failed capture, so callers are responsible for catching their own
        #: persistence errors and reporting them in the media state.
        self.on_captured = on_captured

    @staticmethod
    def _jobs(record: dict) -> list[MediaJob]:
        collection_id, platform, source_id, refs = MediaDownloader._record_fields(record)
        source_hash = hashlib.sha256(source_id.encode()).hexdigest()[:16]
        jobs: list[MediaJob] = []
        for position, ref in enumerate(refs):
            url = str(ref.get("url") or "")
            if not url:
                continue
            media_index = int(ref.get("media_index", position))
            jobs.append(MediaJob(
                media_key=f"{collection_id}:{platform}:{source_hash}:{media_index}",
                collection_id=collection_id,
                platform=platform,
                source_id=source_id,
                media_index=media_index,
                kind=str(ref.get("kind") or "unknown"),
                url=url,
            ))
        return jobs

    @staticmethod
    def _attach_reference(record: dict, job: MediaJob, captured: dict) -> None:
        """Copy a verified capture onto the canonical reference before it is written."""
        content = record.setdefault("content", {})
        refs = content.setdefault("media_references", [])
        for position, ref in enumerate(refs):
            if not isinstance(ref, dict):
                continue
            if int(ref.get("media_index", position)) != job.media_index:
                continue
            if str(ref.get("url") or "") != job.url:
                continue
            ref["object_ref"] = captured["local_path"]
            ref["checksum"] = captured["sha256"]
            metadata = ref.setdefault("metadata", {})
            metadata["byte_size"] = captured["byte_size"]
            metadata["mime_type"] = captured["mime_type"]
            metadata["download_status"] = "completed"
            return

    def register_record(self, record: dict) -> int:
        """Register references and reconcile bytes captured before canonical JSON."""
        reconciled = 0
        for job in self._jobs(record):
            self.store.register_media_reference(
                job.url, job.media_key, job.platform, job.source_id, job.media_index
            )
            captured = self.store.captured_media(job.url)
            if captured is None and job.kind == "video" and _VIDEO_PAGE.search(job.source_id):
                # The bytes arrived before this record, from a URL the CDN invented for the
                # response. A single-video page has exactly one video, so its newest capture
                # is this record's video.
                captured = next(
                    iter(self.store.captured_media_for_document(job.source_id)), None
                )
            if captured is not None:
                self._complete(job, captured)
                self._attach_reference(record, job, captured)
                reconciled += 1
        return reconciled

    def capture(self, url: str, body: bytes, mime_type: str, document_url: str = "") -> dict:
        """Store a bounded browser response once and link every known reference."""
        mime = (mime_type or "application/octet-stream").split(";", 1)[0].strip()
        checksum = hashlib.sha256(body).hexdigest()
        extension = (mimetypes.guess_extension(mime) or ".bin").replace(".jpe", ".jpg")
        path = self.backend.save(f"captured/{checksum}{extension}", body, mime)
        self.store.record_captured_media(
            url, path, checksum, len(body), mime, document_url
        )
        captured = self.store.captured_media(url)
        assert captured is not None
        references = self._references(url, document_url)
        for ref in references:
            job = MediaJob(
                media_key=ref["media_key"],
                collection_id=ref["media_key"].split(":", 1)[0],
                platform=ref["platform"],
                source_id=ref["document_id"],
                media_index=ref["media_index"],
                kind="unknown",
                # The canonical reference URL, not the URL this response arrived on: the
                # record (and the Mongo link) is keyed by what the page declared.
                url=ref.get("url") or url,
            )
            self._complete(job, captured)
            if self.on_captured is not None:
                try:
                    self.on_captured(job, captured)
                except Exception:  # noqa: BLE001 - bytes are durable; link repair is recoverable
                    # The upload is already verified. Do not tell the browser the capture
                    # failed and provoke a duplicate upload; the recovery worker will
                    # reconcile the Mongo link from the verified media state.
                    pass
        return {
            "status": "completed" if references else "pending_link",
            "local_path": path,
            "sha256": checksum,
            "byte_size": len(body),
            "mime_type": mime,
            "linked": len(references),
        }

    def _references(self, url: str, document_url: str) -> list[dict]:
        """Which references may accept these bytes.

        Exact URL first. TikTok signs its play address per page render and the CDN then
        answers from a *different* path than the one the page state holds, so the captured
        URL is not a URL any record carries (measured live in #178: the speech was served
        from `…/tos/no1a/…/osIzl…` while the record held `…/tos/useast2a/…/o8gsg…`). The
        page the request came from is the stable key, but only a single-video page may be
        used: a profile feed plays many videos under one document URL and guessing would
        attribute one video's bytes to another video's record.
        """
        references = self.store.media_references_for_url(url)
        if references or not document_url or not _VIDEO_PAGE.search(document_url):
            return references
        candidates = self.store.media_references_for_document(document_url)
        # media_key carries the media index, so one record's video and thumbnail are two
        # keys; compare the record part, and never attribute across two records.
        if len({candidate["media_key"].rsplit(":", 1)[0] for candidate in candidates}) != 1:
            return []
        return [min(candidates, key=lambda candidate: int(candidate["media_index"]))]

    def _complete(self, job: MediaJob, captured: dict) -> None:
        self.store.record_media(
            job.media_key,
            job.platform,
            job.source_id,
            job.media_index,
            job.url,
            captured["local_path"],
            captured["sha256"],
            captured["byte_size"],
            captured["mime_type"],
            "completed",
            None,
            200,
        )
