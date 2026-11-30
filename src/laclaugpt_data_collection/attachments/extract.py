"""Find the attachments in a captured post, per platform, without guessing (issue #383).

The collectors store platform payloads whose shape differs and drifts. Extracting media URLs is therefore
its own small, pure, tested layer: it reads only fields that identify a *file the post actually attaches*,
and it refuses to invent one.

Two rules learned from the shapes themselves:

* **A link preview is not an attachment.** Bluesky `external.thumb`, X `card.image` and Mastodon
  `preview_url` are derived thumbnails of a page, not files the author attached. Archiving them would fill
  the bucket with crops of other people's homepages and would quietly turn link enrichment into multimodal
  collection, which the issue keeps out of scope.
* **A video is a variant list, not a URL.** X gives `video_info.variants` with bitrates; the right pick is
  the highest-bitrate `mp4`, and picking `m3u8` would archive a playlist that cannot be played offline.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping


@dataclass(frozen=True, slots=True)
class AttachmentRef:
    url: str
    mime_hint: str = ""
    attachment_id: str = ""
    kind: str = ""


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _best_video_variant(variants: Iterable[Mapping[str, Any]]) -> str:
    best_url, best_rate = "", -1
    for variant in variants:
        url = str(variant.get("url") or "")
        mime = str(variant.get("content_type") or variant.get("contentType") or "")
        if not url.lower().startswith("https://"):
            continue
        if "mp4" not in mime.casefold() and not url.lower().split("?")[0].endswith(".mp4"):
            continue
        rate = int(variant.get("bitrate") or 0)
        if rate > best_rate:
            best_url, best_rate = url, rate
    return best_url


def x_attachments(payload: Mapping[str, Any]) -> list[AttachmentRef]:
    """X/Twitter: photos, videos (best mp4 variant), GIFs. Never the card image."""
    found: list[AttachmentRef] = []
    for holder in (
        payload.get("extended_entities"),
        payload.get("entities"),
        (payload.get("legacy") or {}).get("extended_entities"),
        (payload.get("legacy") or {}).get("entities"),
    ):
        for media in _as_list((holder or {}).get("media")):
            kind = str(media.get("type") or "")
            media_id = str(media.get("id_str") or media.get("id") or "")
            if kind in {"photo", "animated_gif"}:
                url = str(media.get("media_url_https") or media.get("media_url") or "")
                if url.startswith("https://"):
                    suffix = "gif" if kind == "animated_gif" else "jpg"
                    found.append(
                        AttachmentRef(
                            url=url, mime_hint=f"image/{suffix}", attachment_id=media_id, kind=kind
                        )
                    )
            elif kind == "video":
                best = _best_video_variant(
                    _as_list((media.get("video_info") or {}).get("variants"))
                )
                if best:
                    found.append(
                        AttachmentRef(
                            url=best, mime_hint="video/mp4", attachment_id=media_id, kind=kind
                        )
                    )
        if found:
            break
    return found


def bluesky_attachments(payload: Mapping[str, Any]) -> list[AttachmentRef]:
    """Bluesky: `embed.images[].fullsize`, `embed.video`, and the media half of a quote-with-media."""
    record = payload.get("record") if isinstance(payload.get("record"), Mapping) else payload
    embed = payload.get("embed") or ((record or {}).get("embed") if isinstance(record, Mapping) else None)
    embeds: list[Mapping[str, Any]] = []
    if isinstance(embed, Mapping):
        embeds.append(embed)
        for key in ("media", "record"):
            nested = embed.get(key)
            if isinstance(nested, Mapping) and nested.get("$type", "").endswith("embed#view"):
                embeds.append(nested)

    found: list[AttachmentRef] = []
    for item in embeds:
        for image in _as_list(item.get("images")):
            url = str(image.get("fullsize") or "")
            if url.startswith("https://"):
                found.append(
                    AttachmentRef(
                        url=url,
                        mime_hint=str(image.get("mimeType") or "image/jpeg"),
                        attachment_id=str(image.get("cid") or ""),
                        kind="image",
                    )
                )
        video = item.get("video")
        if isinstance(video, Mapping):
            url = str(video.get("ref", {}).get("$link") or video.get("url") or "")
            if url.startswith("https://"):
                found.append(AttachmentRef(url=url, mime_hint="video/mp4", kind="video"))
        for external in ([item["external"]] if isinstance(item.get("external"), Mapping)
                         else _as_list(item.get("external"))):
            # A link card is metadata; only an explicitly attached PDF is archived.
            if str(external.get("mimeType") or "").casefold() == "application/pdf":
                url = str(external.get("uri") or "")
                if url.startswith("https://"):
                    found.append(
                        AttachmentRef(url=url, mime_hint="application/pdf", kind="document")
                    )
    return found


def mastodon_attachments(payload: Mapping[str, Any]) -> list[AttachmentRef]:
    """Mastodon: `media_attachments[].url` (never `preview_url`)."""
    found: list[AttachmentRef] = []
    for media in _as_list(payload.get("media_attachments")):
        url = str(media.get("url") or "")
        if not url.startswith("https://"):
            continue
        kind = str(media.get("type") or "")
        mime = (
            "video/mp4"
            if kind in {"video", "gifv"}
            else str(media.get("mime_type") or "image/jpeg")
        )
        if kind == "image" and not str(media.get("mime_type") or "").startswith("image/"):
            mime = "image/jpeg"
        found.append(
            AttachmentRef(
                url=url, mime_hint=mime, attachment_id=str(media.get("id") or ""), kind=kind
            )
        )
    return found


def attachments_for(platform: str, payload: Mapping[str, Any]) -> list[AttachmentRef]:
    """Dispatch on the platform the collector recorded. Unknown platforms yield nothing, not a guess."""
    name = platform.strip().casefold()
    if name in {"x", "twitter", "x.com"}:
        return x_attachments(payload)
    if name in {"bluesky", "bsky", "atproto"}:
        return bluesky_attachments(payload)
    if name in {"mastodon", "fediverse"}:
        return mastodon_attachments(payload)
    return []
