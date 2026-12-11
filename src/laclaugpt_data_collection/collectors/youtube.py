"""YouTube metadata and published transcript collection."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

from ..models import CollectionProvenance, MediaReference, NormalizedRecord
from .base import CollectionResult

_STATUS_RE = re.compile("[0-9][0-9][0-9]")

#: Caption languages AI26 asks for, in order; Finnish and Swedish are included.
#: A missing caption track is a documented gap, never a reason to fetch audio.
TRANSCRIPT_LANGUAGES: tuple[str, ...] = ("en", "en-US", "en-GB", "fi", "sv")


def fetch_published_transcript(
    video_id: str, *, languages: tuple[str, ...] = TRANSCRIPT_LANGUAGES
) -> tuple[str, str, str]:
    """Return ``(text, source, reason)`` from a video's *published* captions (issue #494).

    The AI26 directive allows an existing transcript, never one we produce: this reads YouTube's
    own caption track through the public timed-text endpoint and returns a reason instead of text
    when none exists. It never downloads audio or video, and never substitutes the description for
    a transcript — a gap stays a gap.
    """
    if not video_id:
        return "", "", "no_video_id"
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
    except ImportError:  # optional dependency; the caller records the gap
        return "", "", "transcript_api_missing"
    try:
        fetched = YouTubeTranscriptApi().fetch(video_id, languages=list(languages))
        segments = (
            fetched.to_raw_data() if hasattr(fetched, "to_raw_data") else list(fetched)
        )
    except Exception as exc:  # noqa: BLE001 - any caption failure is a documented gap
        return "", "", f"captions_unavailable:{type(exc).__name__}"
    pieces: list[str] = []
    for segment in segments:
        value = (
            segment.get("text")
            if isinstance(segment, dict)
            else getattr(segment, "text", "")
        )
        text = str(value or "").strip()
        if text:
            pieces.append(text)
    body = " ".join(pieces).strip()
    if not body:
        return "", "", "captions_empty"
    return body, "youtube-published-captions", ""


class YouTubeCollectionError(RuntimeError):
    """YouTube acquisition failure with orchestration-readable retry state."""

    def __init__(
        self,
        message: str,
        *,
        retryable: bool,
        status_code: int | None = None,
        retry_after: str | None = None,
        reason: str = "",
    ) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.status_code = status_code
        self.retry_after = retry_after
        self.reason = reason


def _raw_ref(prefix: str | None, video_id: str) -> str:
    if not prefix:
        return ""
    return f"{prefix.rstrip('/')}/{video_id}.json"


def map_video(
    info: dict[str, Any],
    *,
    raw_ref: str = "",
    transcript: str = "",
    transcript_source: str = "",
    transcript_requested: bool = False,
) -> NormalizedRecord | None:
    """Map source metadata to the canonical record.

    ``transcript`` is the video's own published caption text, when the caller asked for it
    (:class:`YouTubeCollector` with ``transcript=True``, issue #494). Nothing here produces a
    transcript: no audio is downloaded and no speech recognition runs, so a video without published
    captions stays a metadata-only record.
    """
    video_id = str(info.get("id") or "")
    if not video_id:
        return None
    source_url = f"https://www.youtube.com/watch?v={video_id}"
    upload_date = str(info.get("upload_date") or "")
    created_at = upload_date
    if len(upload_date) == 8 and upload_date.isdigit():
        created_at = f"{upload_date[:4]}-{upload_date[4:6]}-{upload_date[6:]}"
    text = transcript or (
        ""
        if transcript_requested
        else str(info.get("description") or info.get("title") or "")
    )
    raw_payload = dict(info)
    if transcript:
        raw_payload["_laclaugpt_transcript"] = transcript
        raw_payload["_laclaugpt_transcript_source"] = transcript_source
    record = NormalizedRecord(
        document_id=video_id,
        platform="youtube",
        author=str(info.get("channel_id") or info.get("uploader_id") or ""),
        author_fullname=str(info.get("channel") or info.get("uploader") or ""),
        timestamp=created_at,
        source_url=source_url,
        text=text,
        raw_payload=raw_payload,
        raw_ref=raw_ref,
        raw_content_type="application/json",
        media_references=[
            MediaReference(
                kind="video",
                media_type="video",
                ref=source_url,
                metadata={
                    "video_id": video_id,
                    "download_required": False,
                    "resolve_media_downstream": True,
                    "duration": info.get("duration"),
                },
            )
        ],
        collection_provenance=CollectionProvenance(
            module="yt-dlp",
            visited_url=source_url,
            transformations=[
                "youtube-source-metadata",
                "legacy-transcript-input" if transcript else "metadata-only",
            ],
            metadata={
                "title": info.get("title"),
                "duration": info.get("duration"),
                "view_count": info.get("view_count"),
                "like_count": info.get("like_count"),
                "webpage_url": info.get("webpage_url"),
                "transcription_deferred_to_analysis": not bool(transcript),
                "transcript_requested": transcript_requested,
                "transcript_source": transcript_source,
            },
        ),
    )
    record.content.title = str(info.get("title") or "") or None
    return record


def _exception_status(exc: Exception) -> tuple[int | None, str | None]:
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    headers = getattr(response, "headers", {}) or {}
    retry_after = headers.get("Retry-After") if hasattr(headers, "get") else None
    if isinstance(status, int):
        return status, str(retry_after) if retry_after not in (None, "") else None
    match = _STATUS_RE.search(str(exc))
    return (int(match.group(0)), None) if match else (None, None)


def _collection_error(exc: Exception) -> YouTubeCollectionError:
    status, retry_after = _exception_status(exc)
    message = str(exc)
    lowered = message.lower()
    quota = "quota" in lowered and ("exceed" in lowered or "limit" in lowered)
    rate_limited = status == 429 or "too many requests" in lowered
    server_error = status is not None and 500 <= status < 600
    transport_error = isinstance(exc, (TimeoutError, ConnectionError, OSError))
    retryable = bool(rate_limited or server_error or transport_error)
    reason = (
        "quota_exceeded"
        if quota
        else "rate_limited"
        if rate_limited
        else "server_error"
        if server_error
        else "transport_error"
        if transport_error
        else "terminal_source_error"
    )
    if quota:
        retryable = False
    return YouTubeCollectionError(
        message or exc.__class__.__name__,
        retryable=retryable,
        status_code=status,
        retry_after=retry_after,
        reason=reason,
    )


def discover_channel_videos(channel_url: str, *, limit: int, loader=None) -> list[str]:
    """Bounded flat channel listing; never downloads a media file."""
    url = urlsplit(channel_url)
    if (
        url.scheme != "https"
        or url.netloc not in {"www.youtube.com", "youtube.com"}
        or not re.fullmatch(
            r"/(?:channel/UC[A-Za-z0-9_-]{22}|@[A-Za-z0-9_.-]+)(?:/videos)?/?", url.path
        )
        or url.query
        or url.fragment
        or not 1 <= limit <= 100
    ):
        raise ValueError("Invalid public YouTube channel URL or limit")
    listing = channel_url.rstrip("/")
    if not listing.endswith("/videos"):
        listing += "/videos"
    if loader is None:
        import yt_dlp

        with yt_dlp.YoutubeDL(
            {
                "quiet": True,
                "no_warnings": True,
                "skip_download": True,
                "extract_flat": True,
                "playlistend": limit,
            }
        ) as ydl:
            info = ydl.extract_info(listing, download=False) or {}
    else:
        info = loader(listing, limit)
    ids = []
    for entry in (info.get("entries") or [])[:limit]:
        if not isinstance(entry, dict):
            continue
        video_id = str(entry.get("id") or "")
        if re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id) and video_id not in ids:
            ids.append(video_id)
    return [f"https://www.youtube.com/watch?v={video_id}" for video_id in ids]


class YouTubeCollector:
    """Collect bounded YouTube metadata pages without doing downstream analysis."""

    def __init__(
        self,
        video_urls: list[str],
        *,
        page_size: int = 25,
        cursor: str | None = None,
        raw_ref_prefix: str | None = None,
        info_loader: Callable[[str], dict[str, Any]] | None = None,
        transcript: bool = False,
        transcript_only: bool = False,
        caption_languages: tuple[str, ...] = TRANSCRIPT_LANGUAGES,
        whisper_fallback: Any | None = None,
        transcript_loader: Callable[[str], tuple[str, str, str]] | None = None,
    ) -> None:
        if page_size < 1:
            raise ValueError("youtube page_size must be at least 1")
        self.video_urls = video_urls
        self.page_size = page_size
        self.cursor = cursor
        self.raw_ref_prefix = raw_ref_prefix
        self.info_loader = info_loader
        self.transcript_only = transcript_only
        self.transcript = transcript or transcript_only
        self.whisper_fallback = whisper_fallback
        #: Injected in tests; production reads the video's own published captions.
        self.transcript_loader = transcript_loader or (
            lambda video_id: fetch_published_transcript(
                video_id, languages=caption_languages
            )
        )

    def _video_info(self, url: str) -> dict[str, Any]:
        if self.info_loader is not None:
            return dict(self.info_loader(url) or {})
        try:
            import yt_dlp
        except ImportError as exc:
            raise RuntimeError(
                "Install the 'youtube' extra for yt-dlp support"
            ) from exc
        try:
            with yt_dlp.YoutubeDL(
                {"quiet": True, "no_warnings": True, "skip_download": True}
            ) as ydl:
                return dict(ydl.extract_info(url, download=False) or {})
        except Exception as exc:
            raise _collection_error(exc) from exc

    def _offset(self) -> int:
        if self.cursor in (None, ""):
            return 0
        try:
            offset = int(str(self.cursor))
        except ValueError as exc:
            raise ValueError(
                "youtube cursor must be a non-negative integer offset"
            ) from exc
        if offset < 0:
            raise ValueError("youtube cursor must be a non-negative integer offset")
        return offset

    def collect(self) -> CollectionResult:
        """Read one page of video URLs and retain only available published transcript text."""
        result = CollectionResult()
        start = self._offset()
        end = min(start + self.page_size, len(self.video_urls))
        for url in self.video_urls[start:end]:
            result.requests_seen += 1
            try:
                info = self._video_info(url)
            except YouTubeCollectionError:
                raise
            except Exception as exc:
                raise _collection_error(exc) from exc
            result.bodies_seen += 1
            if not info:
                continue
            result.raw_items_seen += 1
            video_id = str(info.get("id") or "")
            transcript_text = ""
            transcript_source = ""
            if self.transcript and video_id:
                transcript_text, transcript_source, reason = self.transcript_loader(
                    video_id
                )
                if reason:
                    # A gap is recorded, not papered over: the record stays metadata-only and the
                    # cycle says why, so "no transcript" cannot be mistaken for "not attempted".
                    result.warnings.append(
                        f"youtube {video_id}: no published transcript ({reason})"
                    )
            if self.transcript_only and not transcript_text.strip():
                continue
            if self.transcript_only:
                # Keep only identity/publication metadata and caption text, not video URL manifests.
                info = {
                    k: info[k]
                    for k in (
                        "id",
                        "channel_id",
                        "uploader_id",
                        "channel",
                        "uploader",
                        "upload_date",
                        "title",
                        "webpage_url",
                    )
                    if k in info
                }
            record = map_video(
                info,
                raw_ref=_raw_ref(self.raw_ref_prefix, video_id) if video_id else "",
                transcript=transcript_text,
                transcript_source=transcript_source,
                transcript_requested=self.transcript,
            )
            if record:
                if self.transcript_only:
                    record.content.media_references.clear()
                result.records.append(record)
        if end < len(self.video_urls):
            result.next_cursor = str(end)
        if not result.records:
            result.warnings.append(
                result.zero_result_warning or "No YouTube videos collected"
            )
        return result
