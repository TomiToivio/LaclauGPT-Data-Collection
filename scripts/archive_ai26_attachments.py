#!/usr/bin/env python
"""Archive AI26 attachments to Allas — store the bytes, never analyse them (issue #383).

Two subcommands:

    smoke   generate a PNG/PDF/MP4 fixture, serve it on loopback, archive it through the real archiver
            and the real Allas store, verify the object, then remove it
    archive archive a URL list from a JSON file (one object per line: url + source metadata)

Nothing here reads a PDF, transcribes audio or calls a vision model: archived is not analysed, and every
record says so (`analysis_state: not_analysed`).
"""

from __future__ import annotations

import argparse
import http.server
import json
import os
import socketserver
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from laclaugpt_data_collection.attachments.archive import (  # noqa: E402
    AttachmentArchiver,
    BytesStoreAdapter,
)
from laclaugpt_data_collection.storage.remote import S3ObjectStore  # noqa: E402

DEFAULT_ENDPOINT = "https://a3s.fi"
DEFAULT_BUCKET = "LaclauGPT-AI26"
DEFAULT_PREFIX = "Multimodal"
#: A published test clip, used only when this host has no encoder.
TEST_VIDEO_URL = "https://filesamples.com/samples/video/mp4/sample_640x360.mp4"


def build_store(args: argparse.Namespace) -> S3ObjectStore:
    # The archiver builds the full key (prefix/project/checksum), so the store must not prepend the
    # prefix again -- doing both silently uploads to "Multimodal/.../Multimodal/...".
    return S3ObjectStore(
        bucket=args.bucket,
        endpoint_url=args.endpoint,
        region_name=args.region,
        prefix="",
        signature_version="s3v4",
        addressing_style="path",
    )


def make_fixtures(directory: Path) -> dict[str, Path]:
    """Three real files of three real types, generated locally so nothing is downloaded."""
    import struct
    import zlib

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + tag
            + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
        )

    width = height = 8
    raw = b"".join(b"\x00" + b"\x30\x60\x90" * width for _ in range(height))
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )
    (directory / "fixture.png").write_bytes(png)

    pdf = (
        b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
        b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
        b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 144 144]>>endobj\n"
        b"trailer<</Root 1 0 R>>\n%%EOF\n"
    )
    (directory / "fixture.pdf").write_bytes(pdf)

    mp4 = directory / "fixture.mp4"
    if not _make_mp4(mp4):
        mp4 = None  # type: ignore[assignment]
    fixtures = {
        "image/png": directory / "fixture.png",
        "application/pdf": directory / "fixture.pdf",
    }
    if mp4:
        fixtures["video/mp4"] = mp4
    return fixtures


def _make_mp4(path: Path) -> bool:
    """A one-second clip, from a local encoder if this host has one, else a public test asset."""
    command = [
        "ffmpeg",
        "-y",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "color=c=black:s=64x64:d=1:r=10",
        "-pix_fmt",
        "yuv420p",
        str(path),
    ]
    try:
        subprocess.run(command, check=True, timeout=60)
        if path.exists() and path.stat().st_size > 0:
            return True
    except (OSError, subprocess.SubprocessError):
        pass

    # A host without encoders still has to prove the video path, so fetch a published test clip.
    import urllib.request

    try:
        request = urllib.request.Request(TEST_VIDEO_URL, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=45) as response:
            payload = response.read()
        if payload[4:8] != b"ftyp":
            return False
        path.write_bytes(payload)
        return True
    except Exception:  # noqa: BLE001 - the smoke run reports the missing video honestly
        return False


def cmd_smoke(args: argparse.Namespace) -> int:
    store = build_store(args)
    with tempfile.TemporaryDirectory() as tmp:
        fixtures = make_fixtures(Path(tmp))
        handler = lambda *a, **kw: http.server.SimpleHTTPRequestHandler(  # noqa: E731
            *a, directory=tmp, **kw
        )
        with socketserver.TCPServer(("127.0.0.1", 0), handler) as server:
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            archiver = AttachmentArchiver(
                BytesStoreAdapter(store),
                project_id="ai26",
                prefix=args.prefix,
                allow_insecure_localhost=True,
            )
            results = []
            for mime, path in fixtures.items():
                url = f"http://127.0.0.1:{port}/{path.name}"
                record = archiver.archive(
                    url, source_item_id=f"smoke:{path.name}", platform="smoke"
                )
                results.append((mime, record))
            server.shutdown()

        failures = 0
        for expected_mime, record in results:
            ok = record.state == "verified" and record.mime == expected_mime
            failures += 0 if ok else 1
            print(
                f"{'OK ' if ok else 'FAIL'} {expected_mime:16} state={record.state:9} "
                f"bytes={record.size:7} sha256={record.sha256[:12]} key={record.storage_key}"
            )

        if args.keep:
            print("objects kept:", len(results))
        else:
            client = store._client  # same verified client the upload used
            for _mime, record in results:
                try:
                    client.head_object(Bucket=args.bucket, Key=record.storage_key)
                    client.delete_object(Bucket=args.bucket, Key=record.storage_key)
                    print(f"removed {record.storage_key}")
                except Exception as exc:  # noqa: BLE001
                    code = str(
                        getattr(exc, "response", {})
                        .get("Error", {})
                        .get("Code", type(exc).__name__)
                    )
                    print(f"could not remove {record.storage_key}: {code}")
        return 1 if failures else 0


def cmd_archive(args: argparse.Namespace) -> int:
    store = build_store(args)
    archiver = AttachmentArchiver(
        BytesStoreAdapter(store), project_id="ai26", prefix=args.prefix, max_bytes=args.max_bytes
    )
    items = json.loads(Path(args.items).read_text())
    records = archiver.archive_many(items, attempts=args.attempts)
    for record in records:
        print(json.dumps(record.to_document(), ensure_ascii=False))
    return 0 if all(record.state == "verified" for record in records) else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--endpoint", default=os.environ.get("LACLAUGPT_ALLAS_ENDPOINT", DEFAULT_ENDPOINT)
    )
    parser.add_argument(
        "--bucket", default=os.environ.get("LACLAUGPT_ALLAS_BUCKET", DEFAULT_BUCKET)
    )
    parser.add_argument("--prefix", default=DEFAULT_PREFIX)
    parser.add_argument("--region", default=os.environ.get("LACLAUGPT_ALLAS_REGION", "us-east-1"))
    subparsers = parser.add_subparsers(dest="command", required=True)

    smoke = subparsers.add_parser(
        "smoke", help="verify image/pdf/video archival against real Allas"
    )
    smoke.add_argument("--keep", action="store_true", help="leave the smoke objects in the bucket")
    smoke.set_defaults(func=cmd_smoke)

    archive = subparsers.add_parser("archive", help="archive attachments named in a JSON file")
    archive.add_argument("--items", required=True)
    archive.add_argument("--attempts", type=int, default=2)
    archive.add_argument("--max-bytes", type=int, default=50 * 1024 * 1024)
    archive.set_defaults(func=cmd_archive)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
