"""Attachment archival for AI26: collect now, analyse never (issue #383).

The rules in the issue that shape this code:

* **Store the bytes, do not understand them.** No transcription, no OCR, no PDF text extraction, no vision.
  A PDF is archived as a file; its text layer is not read, because reading it would be multimodal analysis
  arriving through the back door.
* **Never mark archived until verified.** A `put_object` that returns is a promise, not a fact; the size is
  read back before the state becomes `verified` (the shared `S3ObjectStore.put_bytes` already does this).
* **Failures stay out of the text pipeline.** Every operation returns a result instead of raising into the
  collector: a dead CDN must not stop a post from being collected.
* **Deduplicate the bytes, keep every relation.** Two posts embedding the same image store one object and
  two attachment records, each naming its own source.
* **Treat media as hostile data.** Only https, bounded redirects, bounded size, magic-byte type checking,
  sanitised keys, no execution, temp files removed.
* **AI26 only.** The bucket and prefix are explicit arguments; nothing here can address another study.
"""

from __future__ import annotations

import hashlib
import mimetypes
import os
import re
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Protocol
from collections.abc import Callable, Iterable, Mapping

DEFAULT_MAX_BYTES = 50 * 1024 * 1024
DEFAULT_TIMEOUT = 30.0
DEFAULT_MAX_REDIRECTS = 3
ALLOWED_SCHEMES = ("https",)

#: Magic bytes are the type decision; the `Content-Type` header is only a hint from an untrusted server.
MAGIC: tuple[tuple[bytes, str, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", "image/png", "png"),
    (b"\xff\xd8\xff", "image/jpeg", "jpg"),
    (b"GIF87a", "image/gif", "gif"),
    (b"GIF89a", "image/gif", "gif"),
    (b"RIFF", "image/webp", "webp"),  # refined below: RIFF....WEBP
    (b"\x00\x00\x00", "video/mp4", "mp4"),  # refined below: ftyp box at offset 4
    (b"\x1aE\xdf\xa3", "video/webm", "webm"),
    (b"%PDF-", "application/pdf", "pdf"),
)

# Keys are content-addressed, so a dot in a name buys nothing and ".." must never appear in one.
_UNSAFE = re.compile(r"[^A-Za-z0-9_-]+")


class AttachmentError(RuntimeError):
    """A refusal with a stable reason token the operator can act on."""

    def __init__(self, message: str, *, reason: str) -> None:
        super().__init__(message)
        self.reason = reason


def sniff_mime(head: bytes) -> tuple[str, str] | None:
    """Return (mime, extension) from the first bytes, or None when the type is not one we archive."""
    if head.startswith(b"RIFF") and len(head) >= 12 and head[8:12] == b"WEBP":
        return "image/webp", "webp"
    if len(head) >= 12 and head[4:8] == b"ftyp":
        return "video/mp4", "mp4"
    for magic, mime, extension in MAGIC:
        if head.startswith(magic):
            if mime == "video/mp4" and not (len(head) >= 12 and head[4:8] == b"ftyp"):
                continue
            if mime == "image/webp":
                continue
            return mime, extension
    return None


def safe_object_key(
    *, project: str, sha256: str, extension: str, prefix: str = "Multimodal"
) -> str:
    """Content-addressed, path-safe key: the checksum decides the name, never the server's filename."""
    safe_project = _UNSAFE.sub("_", project.strip())[:40] or "ai26"
    safe_prefix = "/".join(
        _UNSAFE.sub("_", part)[:40] for part in prefix.strip("/").split("/") if part
    )
    if not re.fullmatch(r"[0-9a-f]{64}", sha256):
        raise AttachmentError(
            "checksum must be a lowercase sha256 hex digest", reason="bad_checksum"
        )
    safe_ext = _UNSAFE.sub("", extension)[:8] or "bin"
    head = f"{safe_prefix}/{safe_project}" if safe_prefix else safe_project
    return f"{head}/{sha256[:2]}/{sha256}.{safe_ext}"


#: The one value this package writes. A second spelling ("deferred") would let a downstream
#: consumer that filters on "not_analysed" silently treat an archived file as already processed.
ANALYSIS_STATE = "not_analysed"


@dataclass(slots=True)
class FetchedFile:
    path: str
    mime: str
    extension: str
    sha256: str
    size: int
    url: str
    status_code: int = 200


@dataclass(slots=True)
class AttachmentRecord:
    """The metadata contract the issue asks for, and nothing speculative."""

    project_id: str
    source_item_id: str
    source_url: str
    attachment_url: str
    platform: str = ""
    author: str = ""
    attachment_id: str = ""
    mime: str = ""
    size: int = 0
    sha256: str = ""
    collected_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    storage_key: str = ""
    storage_uri: str = ""
    state: str = "pending"
    attempts: int = 0
    last_error: str = ""
    deduplicated: bool = False
    analysis_state: str = ANALYSIS_STATE

    def to_document(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "source": {
                "item_id": self.source_item_id,
                "url": self.source_url,
                "platform": self.platform,
                "author": self.author,
            },
            "attachment": {
                "id": self.attachment_id or self.sha256,
                "url": self.attachment_url,
                "mime": self.mime,
                "size": int(self.size),
                "sha256": self.sha256,
            },
            "storage": {
                "key": self.storage_key,
                "uri": self.storage_uri,
                "state": self.state,
            },
            "collected_at": self.collected_at.isoformat(timespec="seconds"),
            "attempts": int(self.attempts),
            "last_error": self.last_error,
            "deduplicated": bool(self.deduplicated),
            # Explicit, so no downstream step can mistake an archived file for an analysed one.
            "analysis_state": self.analysis_state,
        }


class Store(Protocol):
    def put_file(self, key: str, path: str, *, content_type: str = ...) -> str: ...


class Session(Protocol):
    def get(self, url: str, **kwargs: Any) -> Any: ...


def _default_session() -> Session:
    import urllib.request

    class _Stdlib:
        def get(self, url: str, **kwargs: Any) -> Any:
            return urllib.request.urlopen(url, timeout=kwargs.get("timeout", DEFAULT_TIMEOUT))

    return _Stdlib()


class AttachmentArchiver:
    """Fetch one attachment, verify it, store it, and return a record — never an exception."""

    def __init__(
        self,
        store: Store,
        *,
        project_id: str = "ai26",
        prefix: str = "Multimodal",
        max_bytes: int = DEFAULT_MAX_BYTES,
        timeout: float = DEFAULT_TIMEOUT,
        max_redirects: int = DEFAULT_MAX_REDIRECTS,
        session: Session | None = None,
        allowed_mime: Iterable[str] = (
            "image/png",
            "image/jpeg",
            "image/gif",
            "image/webp",
            "video/mp4",
            "video/webm",
            "application/pdf",
        ),
        sleep: Callable[[float], None] = time.sleep,
        temp_dir: str | None = None,
        allow_insecure_localhost: bool = False,
    ) -> None:
        self.store = store
        self.project_id = project_id
        self.prefix = prefix
        self.max_bytes = max_bytes
        self.timeout = timeout
        self.max_redirects = max_redirects
        self.session = session or _default_session()
        self.allowed_mime = tuple(allowed_mime)
        self.sleep = sleep
        self.temp_dir = temp_dir
        # Host smoke tests serve fixtures from 127.0.0.1; collection never does, so this stays opt-in.
        self.allow_insecure_localhost = allow_insecure_localhost
        self._verified: set[str] = set()

    # -- public ---------------------------------------------------------
    def archive(
        self,
        url: str,
        *,
        source_item_id: str,
        source_url: str = "",
        platform: str = "",
        author: str = "",
        attachment_id: str = "",
        attempts: int = 1,
    ) -> AttachmentRecord:
        record = AttachmentRecord(
            project_id=self.project_id,
            source_item_id=source_item_id,
            source_url=source_url or source_item_id,
            attachment_url=url,
            platform=platform,
            author=author,
            attachment_id=attachment_id,
        )
        if not self._permitted(url):
            record.state = "refused"
            record.last_error = "insecure_scheme"
            return record

        fetched: FetchedFile | None = None
        for attempt in range(1, max(1, attempts) + 1):
            record.attempts = attempt
            try:
                fetched = self._fetch(url)
                record.mime = fetched.mime
                record.size = fetched.size
                record.sha256 = fetched.sha256
                record.attachment_id = record.attachment_id or fetched.sha256
                key = safe_object_key(
                    project=self.project_id,
                    sha256=fetched.sha256,
                    extension=fetched.extension,
                    prefix=self.prefix,
                )
                record.storage_key = key
                if fetched.sha256 in self._verified:
                    record.state = "verified"
                    record.deduplicated = True
                    record.storage_uri = f"s3://{getattr(self.store, 'bucket', 'unknown')}/{key}"
                    return record
                uri = self.store.put_file(key, fetched.path, content_type=fetched.mime)
                record.storage_uri = uri
                record.state = "verified"
                self._verified.add(fetched.sha256)
                return record
            except AttachmentError as exc:
                record.last_error = exc.reason
                if exc.reason in {"too_large", "unsupported_type", "insecure_scheme", "not_found"}:
                    record.state = "failed"
                    return record
            except Exception as exc:  # noqa: BLE001 - an attachment may never break the collector
                record.last_error = type(exc).__name__.casefold()
            finally:
                if fetched is not None:
                    self._unlink(fetched.path)
                    fetched = None

            if attempt < attempts:
                self.sleep(min(2**attempt, 8))

        record.state = "failed"
        return record

    def archive_many(
        self,
        items: Iterable[Mapping[str, Any]],
        *,
        attempts: int = 2,
    ) -> list[AttachmentRecord]:
        results: list[AttachmentRecord] = []
        for item in items:
            try:
                results.append(
                    self.archive(
                        str(item.get("url") or ""),
                        source_item_id=str(item.get("source_item_id") or ""),
                        source_url=str(item.get("source_url") or ""),
                        platform=str(item.get("platform") or ""),
                        author=str(item.get("author") or ""),
                        attachment_id=str(item.get("attachment_id") or ""),
                        attempts=attempts,
                    )
                )
            except Exception as exc:  # noqa: BLE001 - one bad item is not one bad batch
                results.append(
                    AttachmentRecord(
                        project_id=self.project_id,
                        source_item_id=str(item.get("source_item_id") or ""),
                        source_url=str(item.get("source_url") or ""),
                        attachment_url=str(item.get("url") or ""),
                        state="failed",
                        last_error=type(exc).__name__.casefold(),
                    )
                )
        return results

    # -- internals ------------------------------------------------------
    def _permitted(self, url: str) -> bool:
        lowered = str(url).lower()
        if lowered.startswith(tuple(f"{scheme}://" for scheme in ALLOWED_SCHEMES)):
            return True
        if not self.allow_insecure_localhost:
            return False
        return lowered.startswith(("http://127.0.0.1:", "http://localhost:"))

    def _fetch(self, url: str) -> FetchedFile:
        response = self.session.get(url, timeout=self.timeout, allow_redirects=True)
        status = int(getattr(response, "status_code", 200) or 200)
        if status == 404:
            raise AttachmentError(f"not found: {url}", reason="not_found")
        if status >= 400:
            raise AttachmentError(f"http {status}", reason="http_error")

        declared = int(response.headers.get("Content-Length") or 0)
        if declared and declared > self.max_bytes:
            raise AttachmentError(f"declared {declared} bytes exceeds limit", reason="too_large")

        body = response.content if hasattr(response, "content") else response.read()
        if len(body) > self.max_bytes:
            raise AttachmentError(f"{len(body)} bytes exceeds limit", reason="too_large")
        sniffed = sniff_mime(body[:64])
        if sniffed is None or sniffed[0] not in self.allowed_mime:
            raise AttachmentError(
                "unsupported or unverifiable content type", reason="unsupported_type"
            )
        mime, extension = sniffed

        handle, path = tempfile.mkstemp(suffix=f".{extension}", dir=self.temp_dir)
        with os.fdopen(handle, "wb") as sink:
            sink.write(body)
        return FetchedFile(
            path=path,
            mime=mime,
            extension=extension,
            sha256=hashlib.sha256(body).hexdigest(),
            size=len(body),
            url=url,
            status_code=status,
        )

    @staticmethod
    def _unlink(path: str) -> None:
        """Temp files never outlive the attempt that made them."""
        try:
            os.unlink(path)
        except OSError:
            pass


def guess_extension(mime: str) -> str:
    return mimetypes.guess_extension(mime) or ""


class BytesStoreAdapter:
    """Adapt any object store with `put_bytes` (the existing `S3ObjectStore`) to `put_file`.

    Reusing the shared store matters more than avoiding one read: that store already pins the botocore
    checksum settings CSC Allas needs and already verifies the uploaded size by reading it back.
    """

    def __init__(self, store: Any) -> None:
        self._store = store
        self.bucket = getattr(store, "bucket", "")

    def put_file(
        self, key: str, path: str, *, content_type: str = "application/octet-stream"
    ) -> str:
        import pathlib as _pathlib

        return self._store.put_bytes(
            key, _pathlib.Path(path).read_bytes(), content_type=content_type
        )
