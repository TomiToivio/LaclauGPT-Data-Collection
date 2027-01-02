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
from typing import Any
from collections.abc import Iterable, Mapping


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
    embed = payload.get("embed") or (
        (record or {}).get("embed") if isinstance(record, Mapping) else None
    )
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
        for external in (
            [item["external"]]
            if isinstance(item.get("external"), Mapping)
            else _as_list(item.get("external"))
        ):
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


def tiktok_attachments(payload: Mapping[str, Any]) -> list[AttachmentRef]:
    """TikTok: the video file, or the images of a photo post. Never the cover of a video.

    The captured item is the API's `itemStruct`. A video post carries `video.playAddr`
    (the web-playable file) and `video.downloadAddr`; a photo post carries
    `imagePost.images[].imageURL.urlList`.
    """
    found: list[AttachmentRef] = []
    item_id = str(payload.get("id") or "")

    images = _as_list((payload.get("imagePost") or {}).get("images"))
    for index, image in enumerate(images):
        urls = _as_list(((image or {}).get("imageURL") or {}).get("urlList"))
        url = next((str(u) for u in urls if str(u).startswith("https://")), "")
        if url:
            found.append(
                AttachmentRef(
                    url=url,
                    mime_hint="image/jpeg",
                    attachment_id=f"{item_id}:{index}",
                    kind="image",
                )
            )
    if found:
        return found

    video = payload.get("video") or {}
    url = str(video.get("playAddr") or video.get("downloadAddr") or "")
    if url.startswith("https://"):
        found.append(
            AttachmentRef(url=url, mime_hint="video/mp4", attachment_id=item_id, kind="video")
        )
    return found


def _instagram_media(item: Mapping[str, Any]) -> list[AttachmentRef]:
    found: list[AttachmentRef] = []
    pk = str(item.get("pk") or item.get("id") or item.get("code") or "")

    versions = _as_list(item.get("video_versions"))
    if versions:
        url = next(
            (
                str(v.get("url") or "")
                for v in versions
                if str(v.get("url") or "").startswith("https://")
            ),
            "",
        )
        if url:
            found.append(
                AttachmentRef(url=url, mime_hint="video/mp4", attachment_id=pk, kind="video")
            )
        return found

    candidates = _as_list((item.get("image_versions2") or {}).get("candidates"))
    ordered = sorted(
        (c for c in candidates if str(c.get("url") or "").startswith("https://")),
        key=lambda c: int(c.get("width") or 0) * int(c.get("height") or 0),
        reverse=True,
    )
    if ordered:
        found.append(
            AttachmentRef(
                url=str(ordered[0]["url"]), mime_hint="image/jpeg", attachment_id=pk, kind="image"
            )
        )
        return found

    fallback = str(item.get("display_url") or "")
    if fallback.startswith("https://"):
        found.append(
            AttachmentRef(url=fallback, mime_hint="image/jpeg", attachment_id=pk, kind="image")
        )
    return found


def instagram_attachments(payload: Mapping[str, Any]) -> list[AttachmentRef]:
    """Instagram: video or image of a post/reel, including every carousel child.

    A partial item (a timeline payload trimmed to caption fields) yields nothing: it carries
    no media URL, and inventing one would archive the wrong file.
    """
    if payload.get("_laclaugpt_partial"):
        return []
    found = _instagram_media(payload)
    if found:
        return found
    carousel: list[AttachmentRef] = []
    for index, child in enumerate(_as_list(payload.get("carousel_media"))):
        for ref in _instagram_media(child or {}):
            carousel.append(
                AttachmentRef(
                    url=ref.url,
                    mime_hint=ref.mime_hint,
                    attachment_id=f"{ref.attachment_id}:{index}",
                    kind=ref.kind,
                )
            )
    return carousel


def attachments_for(platform: str, payload: Mapping[str, Any]) -> list[AttachmentRef]:
    """Dispatch on the platform the collector recorded. Unknown platforms yield nothing, not a guess."""
    name = platform.strip().casefold()
    if name in {"x", "twitter", "x.com"}:
        return x_attachments(payload)
    if name in {"bluesky", "bsky", "atproto"}:
        return bluesky_attachments(payload)
    if name in {"mastodon", "fediverse"}:
        return mastodon_attachments(payload)
    if name in {"tiktok"}:
        return tiktok_attachments(payload)
    if name in {"instagram", "ig"}:
        return instagram_attachments(payload)
    return []
