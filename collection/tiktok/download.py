"""Immediate download, verified Allas upload, and nothing claimed before it is true (#581).

A TikTok video URL expires in minutes, so the download must begin the moment the capture is parsed —
not at the next cron tick. Two invariants are the whole point of this module:

* bytes are **downloaded before** the record claims anything, and uploaded **immediately** after;
* ``source_downloaded`` becomes true only when a read-back of the object matched the SHA-256 and the
  size of the file that was sent. An upload that returned 200 but stored something else is not an
  archive, and a record that says otherwise poisons every downstream decision.

The fetcher and the uploader are injected, so the whole path is testable without a network or Allas
credentials. The defaults are the real ones.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

#: Bounded because a capture pipeline that waits forever is a capture pipeline that stalls.
DEFAULT_TIMEOUT_SECONDS = 60
DEFAULT_MAX_BYTES = 512 * 1024 * 1024

#: Container signatures. A 200 response with an HTML error page is the classic "downloaded" failure.
PLAYABLE_MAGIC = (b"ftyp", b"\x1aE\xdf\xa3", b"FLV", b"GIF8", b"\x00\x00\x00\x0cjP  ")


class DownloadError(RuntimeError):
    """The bytes could not be fetched, or what arrived is not playable media."""


class UploadError(RuntimeError):
    """The object could not be stored, or the stored object did not match what was sent."""


class Fetcher(Protocol):
    def fetch(self, url: str) -> bytes: ...


class Uploader(Protocol):
    def put(self, key: str, payload: bytes, *, content_type: str) -> str: ...


@dataclass
class MediaResult:
    source_url: str
    allas_uri: str = ""
    sha256: str = ""
    bytes: int = 0
    error: str = ""


def looks_playable(payload: bytes) -> bool:
    """A cheap structural check. It cannot prove the container is valid, and does not pretend to.

    Real validation belongs to the analysis side; what this rejects is the failure that actually
    happens in practice — an HTML error page or an empty body saved under a .mp4 name.
    """
    if len(payload) < 512:
        return False
    return any(signature in payload[:64] for signature in PLAYABLE_MAGIC)


def media_key(source_type: str, source_id: str, sha256: str, suffix: str = "mp4") -> str:
    """Content-addressed: the same bytes are stored once, whoever downloaded them and whenever."""
    return f"{source_type}/{sha256[:2]}/{sha256}.{suffix}"


class HttpFetcher:
    """The real fetcher: streamed, size-capped, time-limited."""

    def __init__(
        self, *, timeout: int = DEFAULT_TIMEOUT_SECONDS, max_bytes: int = DEFAULT_MAX_BYTES
    ) -> None:
        self.timeout = timeout
        self.max_bytes = max_bytes

    def fetch(self, url: str) -> bytes:
        import httpx

        chunks: list[bytes] = []
        total = 0
        with httpx.stream("GET", url, timeout=self.timeout, follow_redirects=True) as response:
            if response.status_code != 200:
                raise DownloadError(f"HTTP {response.status_code}")
            for chunk in response.iter_bytes():
                total += len(chunk)
                if total > self.max_bytes:
                    raise DownloadError(f"media exceeds {self.max_bytes} bytes")
                chunks.append(chunk)
        return b"".join(chunks)


class AllasUploader:
    """Minimal verified put against the private Allas bucket.

    Configuration comes from the environment only — ``LACLAUGPT_S3_*`` (bucket, endpoint, keys) — and a
    missing setting raises rather than writing somewhere unexpected.
    """

    def __init__(self, *, client: Any | None = None, bucket: str | None = None) -> None:
        self.bucket = bucket or os.environ.get("LACLAUGPT_S3_BUCKET", "")
        if not self.bucket:
            raise UploadError("LACLAUGPT_S3_BUCKET is not set")
        if client is not None:
            self._client = client
        else:
            import boto3

            self._client = boto3.client(
                "s3",
                endpoint_url=os.environ.get("LACLAUGPT_S3_ENDPOINT_URL") or None,
                region_name=os.environ.get("LACLAUGPT_S3_REGION") or None,
                aws_access_key_id=os.environ.get("LACLAUGPT_S3_ACCESS_KEY_ID") or None,
                aws_secret_access_key=os.environ.get("LACLAUGPT_S3_SECRET_ACCESS_KEY") or None,
            )

    def put(self, key: str, payload: bytes, *, content_type: str = "video/mp4") -> str:
        digest = hashlib.sha256(payload).hexdigest()
        self._client.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=payload,
            ContentType=content_type,
            Metadata={"sha256": digest},
        )
        response = self._client.get_object(Bucket=self.bucket, Key=key)
        body = response["Body"]
        checksum = hashlib.sha256()
        size = 0
        try:
            for chunk in iter(lambda: body.read(1024 * 1024), b""):
                checksum.update(chunk)
                size += len(chunk)
        finally:
            body.close()
        if checksum.hexdigest() != digest or size != len(payload):
            raise UploadError("stored object bytes do not match the uploaded video")
        return f"s3://{self.bucket}/{key}"


def download_and_archive(
    *,
    source_url: str,
    source_id: str,
    source_type: str,
    media_url: str,
    fetcher: Fetcher,
    uploader: Uploader,
    staging_dir: Path | None = None,
) -> MediaResult:
    """Fetch, verify, upload, verify again. Every failure returns an :class:`MediaResult` with a reason.

    Nothing here touches the database: the caller decides when a state field may change, and this
    function's result is the evidence for that decision.
    """
    result = MediaResult(source_url=source_url)
    try:
        payload = fetcher.fetch(media_url)
        if not looks_playable(payload):
            raise DownloadError(
                "response is not playable media (HTML error page, empty body, or unknown container)"
            )
        digest = hashlib.sha256(payload).hexdigest()
        result.sha256, result.bytes = digest, len(payload)

        if staging_dir is not None:
            staging_dir.mkdir(parents=True, exist_ok=True)
            staged = staging_dir / f"{source_id}-{digest[:12]}.mp4"
            staged.write_bytes(payload)

        key = media_key(source_type, source_id, digest)
        result.allas_uri = uploader.put(key, payload, content_type="video/mp4")
        if not result.allas_uri:
            raise UploadError("uploader returned no reference")
        return result
    except (DownloadError, UploadError, OSError) as exc:
        result.error = f"{type(exc).__name__}: {exc}"[:300]
        result.allas_uri = ""
        return result
