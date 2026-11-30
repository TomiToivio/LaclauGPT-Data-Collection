"""Attachments are collected, never analysed, and never allowed to break text collection (#383)."""

from __future__ import annotations

import hashlib

import pytest

from laclaugpt_data_collection.attachments.archive import (
    AttachmentArchiver,
    BytesStoreAdapter,
    safe_object_key,
    sniff_mime,
)

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 200
PDF = b"%PDF-1.7\n" + b"1 0 obj<<>>endobj\n" * 20
MP4 = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + b"\x00" * 100
HTML = b"<!doctype html><html><body>not media</body></html>"


class Response:
    def __init__(
        self, body: bytes, status: int = 200, headers: dict[str, str] | None = None
    ) -> None:
        self.content = body
        self.status_code = status
        self.headers = headers or {}

    def read(self) -> bytes:
        return self.content


class Session:
    def __init__(self, mapping: dict[str, Response]) -> None:
        self.mapping = mapping
        self.calls: list[str] = []

    def get(self, url: str, **kwargs):
        self.calls.append(url)
        return self.mapping[url]


class Store:
    bucket = "ai26-test"

    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}

    def put_file(
        self, key: str, path: str, *, content_type: str = "application/octet-stream"
    ) -> str:
        from pathlib import Path

        self.objects[key] = (Path(path).read_bytes(), content_type)
        return f"s3://{self.bucket}/{key}"


def archiver(session: Session, store: Store, **kwargs) -> AttachmentArchiver:
    kwargs.setdefault("sleep", lambda _seconds: None)
    return AttachmentArchiver(store, session=session, **kwargs)


def test_an_image_is_stored_and_verified() -> None:
    store = Store()
    record = archiver(Session({"https://x.test/a.png": Response(PNG)}), store).archive(
        "https://x.test/a.png",
        source_item_id="x:1",
        source_url="https://x.test/post/1",
        platform="x",
    )

    assert record.state == "verified"
    assert record.mime == "image/png"
    assert record.size == len(PNG)
    assert record.sha256 == hashlib.sha256(PNG).hexdigest()
    key = next(iter(store.objects))
    assert key.startswith("Multimodal/ai26/")
    assert key.endswith(f"{record.sha256}.png")
    assert record.storage_uri.startswith("s3://ai26-test/Multimodal/")


def test_a_pdf_is_archived_without_being_read() -> None:
    store = Store()
    record = archiver(Session({"https://x.test/p.pdf": Response(PDF)}), store).archive(
        "https://x.test/p.pdf", source_item_id="x:2"
    )

    assert record.state == "verified"
    assert record.mime == "application/pdf"
    # The contract is explicit: archived is not analysed.
    assert record.analysis_state == "not_analysed"
    assert record.to_document()["analysis_state"] == "not_analysed"


def test_a_video_is_archived() -> None:
    store = Store()
    record = archiver(Session({"https://x.test/v.mp4": Response(MP4)}), store).archive(
        "https://x.test/v.mp4", source_item_id="x:3"
    )

    assert record.state == "verified" and record.mime == "video/mp4"
    assert record.to_document()["attachment"]["mime"] == "video/mp4"


def test_html_is_refused_even_when_the_server_calls_it_an_image() -> None:
    store = Store()
    record = archiver(
        Session({"https://x.test/fake.png": Response(HTML, headers={"Content-Type": "image/png"})}),
        store,
    ).archive("https://x.test/fake.png", source_item_id="x:4")

    assert record.state == "failed"
    assert record.last_error == "unsupported_type"
    assert store.objects == {}


def test_the_declared_size_is_enforced_before_downloading() -> None:
    store = Store()
    response = Response(PNG, headers={"Content-Length": str(1024 * 1024 * 1024)})
    record = archiver(
        Session({"https://x.test/huge.png": response}), store, max_bytes=1024
    ).archive("https://x.test/huge.png", source_item_id="x:5")

    assert record.state == "failed"
    assert record.last_error == "too_large"
    assert store.objects == {}


def test_an_oversized_body_is_stopped_even_without_a_length_header() -> None:
    store = Store()
    big = PNG + b"0" * 4096
    record = archiver(
        Session({"https://x.test/big.png": Response(big)}), store, max_bytes=512
    ).archive("https://x.test/big.png", source_item_id="x:6")

    assert record.state == "failed" and record.last_error == "too_large"


def test_insecure_and_unknown_urls_are_refused_without_a_request() -> None:
    store = Store()
    session = Session({})
    box = archiver(session, store)

    for url, reason in (
        ("http://x.test/a.png", "insecure_scheme"),
        ("file:///etc/passwd", "insecure_scheme"),
    ):
        record = box.archive(url, source_item_id="x:7")
        assert record.state == "refused"
        assert record.last_error == reason
    assert session.calls == []


def test_the_same_bytes_from_two_posts_store_one_object_and_two_relations() -> None:
    store = Store()
    session = Session(
        {
            "https://x.test/one.png": Response(PNG),
            "https://b.test/two.png": Response(PNG),
        }
    )
    box = archiver(session, store)

    first = box.archive(
        "https://x.test/one.png", source_item_id="x:1", source_url="https://x.test/1"
    )
    second = box.archive(
        "https://b.test/two.png", source_item_id="bsky:2", source_url="https://b.test/2"
    )

    assert len(store.objects) == 1
    assert first.storage_key == second.storage_key
    assert second.deduplicated is True
    assert first.source_item_id != second.source_item_id
    assert first.to_document()["source"]["item_id"] == "x:1"
    assert second.to_document()["source"]["item_id"] == "bsky:2"


def test_a_transient_failure_is_retried_then_succeeds() -> None:
    store = Store()
    flaky = Response(PNG, status=503)
    good = Response(PNG)

    class FlakySession(Session):
        def get(self, url, **kwargs):
            self.calls.append(url)
            return flaky if len(self.calls) == 1 else good

    record = archiver(FlakySession({"https://x.test/a.png": good}), store).archive(
        "https://x.test/a.png", source_item_id="x:8", attempts=3
    )

    assert record.state == "verified"
    assert record.attempts == 2
    assert record.last_error == "http_error"  # kept: the reader can see a retry happened


def test_a_persistent_failure_stays_a_failure_and_does_not_raise() -> None:
    store = Store()
    session = Session({"https://x.test/a.png": Response(PNG, status=500)})
    record = archiver(session, store).archive(
        "https://x.test/a.png", source_item_id="x:9", attempts=2
    )

    assert record.state == "failed"
    assert record.attempts == 2
    assert store.objects == {}


def test_a_404_is_not_retried() -> None:
    store = Store()
    session = Session({"https://x.test/missing.png": Response(b"", status=404)})
    record = archiver(session, store).archive(
        "https://x.test/missing.png", source_item_id="x:10", attempts=3
    )

    assert record.state == "failed" and record.last_error == "not_found"
    assert len(session.calls) == 1


def test_one_bad_item_does_not_stop_a_batch() -> None:
    store = Store()
    session = Session(
        {
            "https://x.test/ok.png": Response(PNG),
            "https://x.test/bad.png": Response(HTML),
        }
    )
    records = archiver(session, store).archive_many(
        [
            {"url": "https://x.test/bad.png", "source_item_id": "x:1"},
            {"url": "https://x.test/ok.png", "source_item_id": "x:2"},
        ]
    )

    assert [record.state for record in records] == ["failed", "verified"]


def test_keys_are_content_addressed_and_path_safe() -> None:
    digest = "b" * 64
    key = safe_object_key(project="../../etc", sha256=digest, extension="p/df", prefix="Multimodal")

    assert ".." not in key
    assert key.endswith(f"{digest}.pdf")
    assert key.startswith("Multimodal/")

    with pytest.raises(Exception):
        safe_object_key(project="ai26", sha256="nothex", extension="png")


def test_mime_sniffing_refuses_unverifiable_types() -> None:
    assert sniff_mime(PNG)[0] == "image/png"
    assert sniff_mime(PDF)[0] == "application/pdf"
    assert sniff_mime(MP4)[0] == "video/mp4"
    assert sniff_mime(b"RIFF\x00\x00\x00\x00WEBPVP8 ")[0] == "image/webp"
    assert sniff_mime(HTML) is None
    assert sniff_mime(b"MZ\x90\x00") is None  # an executable is never a valid attachment


def test_the_metadata_document_carries_the_fields_the_issue_asks_for() -> None:
    store = Store()
    record = archiver(Session({"https://x.test/a.png": Response(PNG)}), store).archive(
        "https://x.test/a.png",
        source_item_id="x:11",
        source_url="https://x.test/post/11",
        platform="x",
        author="@someone",
        attachment_id="media:11",
    )
    document = record.to_document()

    assert document["source"] == {
        "item_id": "x:11",
        "url": "https://x.test/post/11",
        "platform": "x",
        "author": "@someone",
    }
    assert set(document["attachment"]) == {"id", "url", "mime", "size", "sha256"}
    assert set(document["storage"]) == {"key", "uri", "state"}
    assert document["storage"]["state"] == "verified"
    assert document["collected_at"] and document["attempts"] == 1


def test_the_bytes_store_adapter_reuses_the_shared_object_store() -> None:
    class Shared:
        bucket = "ai26-demo"

        def __init__(self) -> None:
            self.calls = []

        def put_bytes(self, key, payload, *, content_type="application/octet-stream", verify=True):
            self.calls.append((key, len(payload), content_type))
            return f"s3://{self.bucket}/{key}"

    shared = Shared()
    store = Store()
    box = AttachmentArchiver(
        BytesStoreAdapter(shared), session=Session({"https://x.test/a.png": Response(PNG)})
    )
    record = box.archive("https://x.test/a.png", source_item_id="x:12")

    assert record.state == "verified"
    assert shared.calls[0][1] == len(PNG)
    assert shared.calls[0][2] == "image/png"
    assert record.storage_uri.startswith("s3://ai26-demo/Multimodal/")
    assert store.objects == {}


def test_plain_http_is_refused_by_default_but_allowed_for_a_loopback_smoke_test() -> None:
    store = Store()
    body = Response(PNG)

    refused = AttachmentArchiver(store, session=Session({"http://127.0.0.1:9/a.png": body}))
    assert refused.archive("http://127.0.0.1:9/a.png", source_item_id="x:1").state == "refused"

    allowed = AttachmentArchiver(
        store, session=Session({"http://127.0.0.1:9/a.png": body}), allow_insecure_localhost=True
    )
    assert allowed.archive("http://127.0.0.1:9/a.png", source_item_id="x:1").state == "verified"

    # The exception is loopback only, never a public host.
    public = AttachmentArchiver(
        store, session=Session({"http://example.test/a.png": body}), allow_insecure_localhost=True
    )
    assert public.archive("http://example.test/a.png", source_item_id="x:2").state == "refused"
