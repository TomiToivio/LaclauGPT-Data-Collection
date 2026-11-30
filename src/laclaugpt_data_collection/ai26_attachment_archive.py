"""Optional AI26 attachment archival; never dispatches or recomputes analysis."""

from __future__ import annotations

import argparse
import hashlib
import ipaddress
import json
import os
import socket
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import urljoin, urlsplit, urlunsplit
from uuid import uuid4

import httpx

from .attachments import attachments_for
from .attachments.archive import ANALYSIS_STATE
from .config import Settings
from .redis_control import RedisLeaseCoordinator, redis_client
from .storage.remote import S3ObjectStore

ARCHIVE = "source.raw_metadata.ai26_attachment_archive"
MAX_BYTES = 64 * 1024 * 1024


def candidates(record):
    """Only explicit attachments and direct PDF links, never crawl a page."""
    if record.get("project_id") != "ai26":
        raise ValueError("Not AI26")
    content = record.get("content") or {}
    urls = []
    source = record.get("source") or {}
    platform = source.get("platform", "")
    payload = (record.get("raw_capture") or {}).get("payload")
    # API feed responses wrap the actual post; extract only the current item.
    if isinstance(payload, dict):
        if platform == "bluesky" and isinstance(payload.get("post"), dict):
            payload = payload["post"]
        try:
            urls.extend(ref.url for ref in attachments_for(platform, payload))
        except (AttributeError, TypeError, ValueError):
            # A malformed platform payload must not prevent archival of known refs.
            pass
    for ref in (content.get("media_references") or []) + (content.get("file_references") or []):
        if (
            isinstance(ref, dict)
            and ref.get("url")
            and ref.get("kind") not in {"thumbnail", "preview", "quote_image", "quote_video"}
        ):
            urls.append(ref["url"])
    metadata = (record.get("source") or {}).get("raw_metadata") or {}
    for url in metadata.get("external_urls") or []:
        if isinstance(url, str) and urlsplit(url).path.casefold().endswith(".pdf"):
            urls.append(url)
    return list(dict.fromkeys(url for url in urls if isinstance(url, str)))[:50]


def checked_target(url, allowed_hosts):
    parsed = urlsplit(url)
    host = parsed.hostname
    if (
        parsed.scheme != "https"
        or not host
        or parsed.username
        or parsed.password
        or parsed.port not in (None, 443)
        or host.casefold() not in allowed_hosts
    ):
        raise ValueError("URL outside approved HTTPS hosts")
    addresses = sorted({item[4][0] for item in socket.getaddrinfo(host, 443)})
    if not addresses or any(not ipaddress.ip_address(ip).is_global for ip in addresses):
        raise ValueError("Nonpublic address")
    # Pin the checked address for the connection, preserving TLS hostname verification.
    address = addresses[0]
    netloc = f"[{address}]" if ":" in address else address
    return urlunsplit(("https", netloc, parsed.path, parsed.query, "")), host


def media_type(body):
    """Conservative magic-byte allowlist; no extraction or execution."""
    if body.startswith(b"%PDF-"):
        return "application/pdf"
    if body.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if body.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if body.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if body[:4] == b"RIFF" and body[8:12] == b"WEBP":
        return "image/webp"
    if len(body) >= 12 and body[4:8] == b"ftyp":
        return "video/mp4"
    if body.startswith(b"\x1a\x45\xdf\xa3"):
        return "video/webm"
    raise ValueError("Unsupported attachment format")


def fetch(url, allowed_hosts, *, max_bytes=MAX_BYTES, timeout=30):
    """Bound reads, redirects and time; no cookies, auth or access bypass."""
    deadline = time.monotonic() + timeout
    with httpx.Client(trust_env=False, timeout=5, follow_redirects=False) as client:
        for _ in range(4):
            target, host = checked_target(url, allowed_hosts)
            with client.stream(
                "GET",
                target,
                headers={"Host": host, "Accept-Encoding": "identity"},
                extensions={"sni_hostname": host},
            ) as response:
                if response.is_redirect:
                    url = urljoin(url, response.headers["location"])
                    continue
                response.raise_for_status()
                if response.headers.get("content-encoding", "identity").lower() != "identity":
                    raise ValueError("Unexpected content encoding")
                length = response.headers.get("content-length")
                if length is not None and int(length) > max_bytes:
                    raise ValueError("Attachment exceeds size limit")
                body = bytearray()
                for chunk in response.iter_bytes(chunk_size=65536):
                    if time.monotonic() > deadline or len(body) + len(chunk) > max_bytes:
                        raise ValueError("Attachment exceeds resource limits")
                    body.extend(chunk)
                data = bytes(body)
                return data, media_type(data)
    raise ValueError("Redirect limit exceeded")


class VerifiedArchiveStore(S3ObjectStore):
    """Use the established Allas adapter and independently read back the checksum."""

    def put_bytes(self, key, payload, *, content_type="application/octet-stream", verify=True):
        from botocore.exceptions import ClientError

        digest_hex = hashlib.sha256(payload).hexdigest()
        resolved = self._key(key)
        # Conditional creation fences even a worker whose lease expired during PUT.
        # Never fall back to an unconditional overwrite on an unsupported gateway.
        try:
            self._client.head_object(Bucket=self.bucket, Key=resolved)
        except ClientError as exc:
            if exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode") != 404:
                raise
        else:
            return self._verify_existing(resolved, payload)
        try:
            self._client.put_object(
                Bucket=self.bucket,
                Key=resolved,
                Body=payload,
                ContentType=content_type,
                Metadata={"sha256": digest_hex},
                IfNoneMatch="*",
            )
        except ClientError as exc:
            if exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode") != 412:
                raise
        return self._verify_existing(resolved, payload)

    def _verify_existing(self, resolved, payload):
        digest_hex = hashlib.sha256(payload).hexdigest()
        head = self._client.head_object(Bucket=self.bucket, Key=resolved)
        if head.get("Metadata", {}).get("sha256") != digest_hex or head.get("ContentLength") != len(
            payload
        ):
            raise ValueError("Archive verification metadata mismatch")
        reference = f"s3://{self.bucket}/{resolved}"
        response = self._client.get_object(Bucket=self.bucket, Key=resolved)
        body = response["Body"]
        digest = hashlib.sha256()
        size = 0
        try:
            for chunk in body.iter_chunks(chunk_size=65536):
                size += len(chunk)
                if size > len(payload):
                    raise ValueError("Archive verification size mismatch")
                digest.update(chunk)
        finally:
            body.close()
        if size != len(payload) or digest.digest() != hashlib.sha256(payload).digest():
            raise ValueError("Archive verification checksum mismatch")
        return reference


def archive_record(record, collection, objects, *, fetcher, now=None, leases=None, only_url=None):
    """Archive by content digest; persist results without touching handoff or source text."""
    now = now or datetime.now(UTC)
    urls = candidates(record)
    if only_url is not None:
        urls = [url for url in urls if url == only_url]
    counts = {"archived": 0, "failed": 0, "skipped": 0}
    prior = ((record.get("source") or {}).get("raw_metadata") or {}).get(
        "ai26_attachment_archive", {}
    )
    for url in urls:
        attachment_id = hashlib.sha256(url.encode()).hexdigest()
        task_id = f"attachment:{attachment_id}"
        owner = uuid4().hex
        if leases is not None and not leases.claim(task_id, owner, ttl_seconds=300):
            counts["skipped"] += 1
            continue
        try:
            if leases is not None:
                current = collection.find_one(
                    {
                        "_id": record["_id"],
                        "project_id": "ai26",
                        "handoff.revision": (record.get("handoff") or {}).get("revision"),
                    }
                )
                if current is None:
                    counts["skipped"] += 1
                    continue
                prior = ((current.get("source") or {}).get("raw_metadata") or {}).get(
                    "ai26_attachment_archive", {}
                )
            old = prior.get(attachment_id, {})
            attempts = int(old.get("attempts", 0))
            if old.get("state") == "archived" or attempts >= 3:
                counts["skipped"] += 1
                continue
            if old.get("next_attempt_at", "") > now.isoformat():
                counts["skipped"] += 1
                continue
            entry = {
                "attachment_id": attachment_id,
                "source_url": url,
                "source_item_url": record.get("source_url"),
                "source_item_id": (record.get("source_native_ids") or {}).get("document_id"),
                "author": (record.get("source") or {}).get("author"),
                "collected_at": now.isoformat(),
                "attempts": attempts + 1,
                "analysis_state": ANALYSIS_STATE,
            }
            try:
                body, mime = fetcher(url)
                if len(body) > MAX_BYTES or media_type(body) != mime:
                    raise ValueError("Invalid attachment")
                digest = hashlib.sha256(body).hexdigest()
                if leases is not None and not leases.renew(task_id, owner, ttl_seconds=300):
                    counts["skipped"] += 1
                    continue
                digest_task = f"attachment-content:{digest}"
                if leases is not None and not leases.claim(digest_task, owner, ttl_seconds=300):
                    counts["skipped"] += 1
                    continue
                try:
                    ref = objects.put_bytes(
                        f"media/attachments/{digest}", body, content_type=mime, verify=True
                    )
                finally:
                    if leases is not None:
                        leases.release(digest_task, owner)
                entry.update(
                    state="archived",
                    checksum=digest,
                    byte_size=len(body),
                    mime_type=mime,
                    object_ref=ref,
                )
            except Exception as exc:  # noqa: BLE001 - isolate attachment failure, never log source details
                entry.update(
                    state="failed",
                    error_category=type(exc).__name__,
                    next_attempt_at=(now + timedelta(hours=2**attempts)).isoformat(),
                )
            # Compare against original source revision to avoid annotating replaced evidence.
            query = {
                "_id": record["_id"],
                "project_id": "ai26",
                "handoff.revision": (record.get("handoff") or {}).get("revision"),
            }
            if leases is not None and not leases.renew(task_id, owner, ttl_seconds=300):
                counts["skipped"] += 1
                continue
            result = collection.update_one(query, {"$set": {f"{ARCHIVE}.{attachment_id}": entry}})
            counts[entry["state"] if result.matched_count else "skipped"] += 1
        finally:
            if leases is not None:
                leases.release(task_id, owner)
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=25)
    parser.add_argument("--smoke-source", help="exact existing AI26 source URL")
    parser.add_argument("--smoke-attachment", help="exact approved attachment URL on that record")
    args = parser.parse_args()
    if bool(args.smoke_source) != bool(args.smoke_attachment):
        parser.error("both smoke arguments are required")
    if os.environ.get("LACLAUGPT_AI26_ATTACHMENT_ARCHIVE") != "1":
        print('{"status":"disabled"}')
        return 0
    settings = Settings()
    namespace = settings.distributed_namespace
    hosts = frozenset(
        h.strip().casefold()
        for h in os.environ.get("LACLAUGPT_AI26_ATTACHMENT_HOSTS", "").split(",")
        if h.strip()
    )
    if (
        settings.project_id != "ai26"
        or not hosts
        or not 1 <= args.limit <= 100
        or settings.effective_mongodb_collection != namespace.mongo_collection("records")
        or not settings.mongodb_uri
        or not settings.s3_bucket
        or not settings.redis_url
        or not settings.effective_s3_endpoint.startswith("https://")
    ):
        raise SystemExit(
            "AI26 archive requires private scoped Mongo, HTTPS Allas and host allowlist"
        )
    from pymongo import MongoClient

    objects = VerifiedArchiveStore(
        bucket=settings.s3_bucket,
        endpoint_url=settings.effective_s3_endpoint,
        region_name=settings.s3_region,
        access_key_id=settings.effective_s3_access_key,
        secret_access_key=settings.effective_s3_secret_key,
        prefix=namespace.s3_key("media").removesuffix("/media/"),
        signature_version=settings.s3_signature_version,
        addressing_style=settings.s3_addressing_style,
    )
    leases = RedisLeaseCoordinator(redis_client(settings.redis_url), namespace)
    totals = {"archived": 0, "failed": 0, "skipped": 0}
    with MongoClient(settings.mongodb_uri, serverSelectionTimeoutMS=2000) as mongo:
        collection = mongo[settings.mongodb_database][settings.effective_mongodb_collection]
        query = {
            "project_id": "ai26",
            "$or": [
                {"content.media_references.url": {"$exists": True}},
                {"content.file_references.url": {"$exists": True}},
                {"source.raw_metadata.external_urls": {"$exists": True}},
                {
                    "source.platform": {"$in": ["x", "twitter", "bluesky", "mastodon"]},
                    "raw_capture.payload": {"$type": "object"},
                },
            ],
        }
        if args.smoke_source:
            query["source_url"] = args.smoke_source
            args.limit = 1
        for record in (
            collection.find(query)
            .sort("source.raw_metadata.ai26_archive_checked_at", 1)
            .limit(args.limit)
        ):
            counts = archive_record(
                record,
                collection,
                objects,
                fetcher=lambda url: fetch(url, hosts),
                leases=leases,
                only_url=args.smoke_attachment,
            )
            collection.update_one(
                {"_id": record["_id"], "project_id": "ai26"},
                {
                    "$set": {
                        "source.raw_metadata.ai26_archive_checked_at": datetime.now(UTC).isoformat()
                    }
                },
            )
            for key, value in counts.items():
                totals[key] += value
    print(json.dumps(totals))
    return int(totals["failed"] > 0 or (args.smoke_source and totals["archived"] != 1))


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:  # noqa: BLE001 - never expose private endpoints or URLs
        raise SystemExit("AI26 attachment archive unavailable") from None
