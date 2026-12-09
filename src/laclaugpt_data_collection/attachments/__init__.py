"""Attachment archival for AI26 (#383): collect the bytes now, never analyse them.

`analysis_state` is always `not_analysed` on records this package produces. Activation of any frame,
video, OCR, transcription or vision step is a separate, explicitly authorized change.
"""

from .archive import (
    AttachmentArchiver,
    AttachmentError,
    AttachmentRecord,
    BytesStoreAdapter,
    safe_object_key,
    sniff_mime,
)
from .extract import (
    AttachmentRef,
    attachments_for,
    bluesky_attachments,
    instagram_attachments,
    mastodon_attachments,
    tiktok_attachments,
    x_attachments,
)

__all__ = [
    "AttachmentArchiver",
    "AttachmentError",
    "AttachmentRecord",
    "AttachmentRef",
    "BytesStoreAdapter",
    "attachments_for",
    "bluesky_attachments",
    "instagram_attachments",
    "mastodon_attachments",
    "tiktok_attachments",
    "safe_object_key",
    "sniff_mime",
    "x_attachments",
]
