"""Mastodon collection using public/authenticated Mastodon APIs.

Reimplemented from CyborgAnthropology without storage coupling or embedded targets.
"""
from __future__ import annotations

import re
from html import unescape
from typing import Any
from urllib.error import URLError
from urllib.parse import urlsplit

from ..models import CollectionProvenance, MediaReference, NormalizedRecord
from .base import CollectionResult

_TAG_RE = re.compile(r"<[^>]+>")


class MastodonCollectionError(RuntimeError):
    """Mastodon acquisition failure with orchestration-readable retry state."""

    def __init__(
        self,
        message: str,
        *,
        retryable: bool,
        retry_after: str | None = None,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.retry_after = retry_after
        self.status_code = status_code


def map_status(status: dict[str, Any], *, instance_url: str) -> NormalizedRecord | None:
    status_id = str(status.get("id") or "")
    account = status.get("account") if isinstance(status.get("account"), dict) else {}
    username = str(account.get("acct") or account.get("username") or "")
    source_url = str(status.get("url") or "")
    if not source_url and status_id and username:
        source_url = f"{instance_url.rstrip('/')}/@{username.split('@', 1)[0]}/{status_id}"
    if not source_url:
        return None
    html = str(status.get("content") or "")
    text = unescape(_TAG_RE.sub(" ", html))
    text = " ".join(text.split())
    media = []
    for index, item in enumerate(status.get("media_attachments") or []):
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or item.get("remote_url") or item.get("preview_url") or "")
        if url:
            media.append(
                MediaReference(
                    kind=str(item.get("type") or "media"),
                    url=url,
                    media_index=index,
                    metadata={"description": item.get("description")},
                )
            )
    from ..language import resolve_language

    language, language_method = resolve_language(text, declared=str(status.get("language") or ""))
    return NormalizedRecord(
        document_id=status_id or source_url,
        platform="mastodon",
        # #779: the route is observed here (Mastodon API), never guessed.
        collection_method="mastodon",
        author=username,
        author_fullname=str(account.get("display_name") or ""),
        timestamp=str(status.get("created_at") or ""),
        source_url=source_url,
        text=text,
        language=language,
        engagement={
            "favourites_count": status.get("favourites_count"),
            "reblogs_count": status.get("reblogs_count"),
            "replies_count": status.get("replies_count"),
        },
        media_references=media,
        raw_payload=status,
        raw_content_type="application/json",
        collection_provenance=CollectionProvenance(
            module="mastodon-api",
            visited_url=source_url,
            api_url=instance_url,
            transformations=["mastodon-api", "html-to-text", "map-status"],
            metadata={"account_url": account.get("url"), "language_method": language_method,
                      "language_declared_by": "mastodon_status" if language_method == "source_metadata" else ""},
        ),
    )


class MastodonCollector:
    def __init__(
        self,
        instance_url: str,
        *,
        hashtag: str | None = None,
        acct: str | None = None,
        limit: int = 20,
        access_token: str | None = None,
        cursor: str | None = None,
        client: Any | None = None,
    ) -> None:
        self.instance_url = instance_url.rstrip("/")
        self.hashtag = hashtag.lstrip("#") if hashtag else None
        self.acct = acct.lstrip("@") if acct else None
        if self.acct and self.hashtag:
            raise ValueError("Choose an account or a hashtag, not both")
        self.limit = limit
        self.access_token = access_token
        self.cursor = cursor
        self.client = client

    def _client(self) -> Any:
        if self.client is not None:
            return self.client
        try:
            from mastodon import Mastodon
        except ImportError as exc:
            raise RuntimeError("Install the 'mastodon' extra to collect from Mastodon") from exc
        return Mastodon(api_base_url=self.instance_url, access_token=self.access_token)

    @staticmethod
    def _failure_state(exc: Exception) -> tuple[bool, str | None, int | None]:
        response = getattr(exc, "response", None)
        status_value = getattr(exc, "status_code", None) or getattr(response, "status_code", None)
        # Mastodon.py exposes API error HTTP status in exc.args[1].
        if status_value is None and len(exc.args) > 1:
            candidate = exc.args[1]
            if isinstance(candidate, int) and not isinstance(candidate, bool):
                status_value = candidate
        try:
            status_code = int(status_value) if status_value is not None else None
        except (TypeError, ValueError):
            status_code = None
        headers = getattr(response, "headers", None) or getattr(exc, "headers", None) or {}
        retry_after = None
        if hasattr(headers, "get"):
            value = headers.get("Retry-After") or headers.get("retry-after")
            retry_after = str(value) if value not in (None, "") else None
        retryable = (
            status_code == 429
            or bool(status_code is not None and status_code >= 500)
            or isinstance(exc, (ConnectionError, TimeoutError, URLError))
        )
        return retryable, retry_after, status_code

    def collect(self) -> CollectionResult:
        """Resolve the configured account or timeline and map statuses; surface API failures."""
        result = CollectionResult(requests_seen=1)
        client = self._client()
        kwargs: dict[str, Any] = {"limit": self.limit}
        if self.cursor:
            kwargs["max_id"] = self.cursor
        try:
            if self.acct:
                account = client.account_lookup(self.acct)
                resolved = str(account.get("acct") or "").lstrip("@")
                host = urlsplit(self.instance_url).hostname or ""
                expected = self.acct if "@" in self.acct else f"{self.acct}@{host}"
                actual = resolved if "@" in resolved else f"{resolved}@{host}"
                if actual.casefold() != expected.casefold() or not account.get("id"):
                    raise ValueError("Mastodon account lookup did not match the configured acct")
                result.requests_seen += 1
                rows = client.account_statuses(account["id"], **kwargs)
            else:
                rows = (
                    client.timeline_hashtag(self.hashtag, **kwargs)
                    if self.hashtag
                    else client.timeline_public(**kwargs)
                )
        except Exception as exc:  # source library exposes several HTTP exception classes
            retryable, retry_after, status_code = self._failure_state(exc)
            raise MastodonCollectionError(
                str(exc),
                retryable=retryable,
                retry_after=retry_after,
                status_code=status_code,
            ) from exc
        result.bodies_seen = 1
        result.raw_items_seen = len(rows)
        for row in rows:
            record = map_status(dict(row), instance_url=self.instance_url)
            if record:
                if self.acct:
                    record.source.raw_metadata["configured_acct"] = self.acct
                    record.provenance[-1].metadata["configured_acct"] = self.acct
                result.records.append(record)
        if rows:
            last = rows[-1]
            last_id = last.get("id") if isinstance(last, dict) else getattr(last, "id", None)
            result.next_cursor = str(last_id) if last_id not in (None, "") else None
        if not result.records:
            result.warnings.append(result.zero_result_warning or "No Mastodon statuses collected")
        return result
