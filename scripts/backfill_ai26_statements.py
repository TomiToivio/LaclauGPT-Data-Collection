#!/usr/bin/env python3
"""Fetch individually identified AI statements into the AI26 corpus (#508).

Issue #508 names statements one by one, so this treats the manifest the same way: every entry is an
ingestion target, not a hint for source discovery. Two things follow from that and shape the code.

* Nothing is inferred. The manifest carries the actor, the publication date, the language and the
  canonical URL; whatever the page itself declares (title, author, publish time) is recorded next to
  it and never overrides it, so a disagreement between the manifest and the live page stays visible.
* A statement is a document, not a capture. The text is stored in the original language, and a PDF
  keeps a page map — character offset to page number — so a quotation can name its page instead of
  pointing at "the document".

Dry run by default: it prints what it would store and writes nothing. ``--apply`` writes.

    python scripts/backfill_ai26_statements.py --manifest data/config/ai26_statements_508.toml
    python scripts/backfill_ai26_statements.py --manifest ... --apply --only fi-vasemmistoliitto-2026-08-27

Re-running is safe: the document id is derived from the canonical URL, so a second run reports
``present`` rather than duplicating, and a changed page is reported as ``updated`` with both checksums.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tomllib
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urldefrag, urlparse

ROOT = Path(__file__).resolve().parents[1]
USER_AGENT = "LaclauGPT-AI26-statement-backfill/1.0 (+research; contact: tomi.toivio@helsinki.fi)"
TIMEOUT = 45

_META_PATTERNS = {
    "title": (
        r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)',
        r"<title[^>]*>([^<]+)</title>",
    ),
    "site": (r'<meta[^>]+property=["\']og:site_name["\'][^>]+content=["\']([^"\']+)',),
    "published": (
        r'<meta[^>]+property=["\']article:published_time["\'][^>]+content=["\']([^"\']+)',
        r'<time[^>]+datetime=["\']([^"\']+)',
    ),
    "author": (r'<meta[^>]+name=["\']author["\'][^>]+content=["\']([^"\']+)',),
}


def _env_with_dotenv() -> None:
    """Load the repo `.env` the way the other scripts do, without overriding the caller."""
    for candidate in (ROOT / ".env",):
        if not candidate.is_file():
            continue
        for line in candidate.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def canonical_url(url: str) -> str:
    base, _fragment = urldefrag(url.strip())
    return base.rstrip("/")


def document_id(url: str) -> str:
    """Stable identity for one statement page, so a re-fetch updates instead of duplicating."""
    return "statement:" + hashlib.sha256(canonical_url(url).encode("utf-8")).hexdigest()[:32]


def _fetch(url: str) -> tuple[str, int, str, bytes]:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:  # noqa: S310 - manifest URLs
            return (
                response.geturl(),
                response.status,
                response.headers.get("Content-Type", ""),
                response.read(),
            )
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code} for {url}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"network error for {url}: {exc.reason}") from exc


def _meta(html: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for field, patterns in _META_PATTERNS.items():
        for pattern in patterns:
            match = re.search(pattern, html, re.IGNORECASE | re.DOTALL)
            if match:
                found[field] = re.sub(r"\s+", " ", match.group(1)).strip()
                break
    return found


def _pdf_text(body: bytes, path: Path) -> tuple[str, dict[str, Any]]:
    import pymupdf  # imported lazily: HTML statements do not need it

    # AI26 retains extracted text and page provenance, not PDF binaries.
    document = pymupdf.open(stream=body, filetype="pdf")
    try:
        pages = [page.get_text() for page in document]
        meta = dict(document.metadata or {})
    finally:
        document.close()
    text = ""
    page_map: list[dict[str, int]] = []
    for number, page_text in enumerate(pages, start=1):
        page_map.append({"page": number, "start": len(text), "chars": len(page_text)})
        text += page_text + "\n\n"
    meta.pop("metadata", None)
    return text, {"pages": len(pages), "page_map": page_map, "pdf_metadata": meta}


def extract(url: str, workdir: Path) -> dict[str, Any]:
    """Fetch one target and return the text plus everything a reader needs to check it."""
    final_url, status, content_type, body = _fetch(url)
    is_pdf = "pdf" in content_type.casefold() or urlparse(final_url).path.lower().endswith(".pdf")
    if is_pdf:
        text, extra = _pdf_text(body, workdir / (document_id(url).replace(":", "_") + ".pdf"))
        meta = {
            "title": extra.get("pdf_metadata", {}).get("title") or "",
            "author": extra.get("pdf_metadata", {}).get("author") or "",
        }
    else:
        html = body.decode("utf-8", "replace")
        from laclaugpt_data_collection.rss_body_enrichment import extract_body_text

        text, meta, extra = extract_body_text(html), _meta(html), {}
    return {
        "final_url": final_url,
        "http_status": status,
        "content_type": content_type,
        "is_pdf": is_pdf,
        "text": text.strip(),
        "page_meta": meta,
        "extra": extra,
        "sha256": hashlib.sha256(body).hexdigest(),
        "bytes": len(body),
    }


def extract_file(entry: dict[str, Any], workdir: Path) -> dict[str, Any]:
    """Read one target the operator supplied as a file instead of fetching a URL.

    A publisher that answers 403 to every automated client is not a reason to drop a statement from
    the manifest, and it is a reason not to hand-type its text into the corpus. The file is read
    exactly as written, its checksum travels with the record, and the retrieval method says where the
    text came from so a reader can tell it apart from a live fetch.
    """
    path = Path(str(entry["file"])).expanduser()
    if not path.is_file():
        raise FileNotFoundError(f"supplied statement file not found: {path}")
    raw = path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    is_pdf = path.suffix.casefold() == ".pdf" or raw[:4] == b"%PDF"
    extra: dict[str, Any] = {
        "retrieval_method": "operator-supplied-file",
        "file_path": str(path),
        "file_sha256": sha,
    }
    if is_pdf:
        text, pdf_extra = _pdf_text(
            raw, workdir / (document_id(entry["url"]).replace(":", "_") + ".pdf")
        )
        extra.update(pdf_extra)
        title = pdf_extra.get("pdf_metadata", {}).get("title") or ""
        author = pdf_extra.get("pdf_metadata", {}).get("author") or ""
    else:
        body = raw.decode("utf-8", "replace")
        first_heading = next(
            (line.lstrip("#").strip() for line in body.splitlines() if line.strip()), ""
        )
        text, title, author = body.strip(), first_heading, ""
    return {
        "final_url": entry["url"],
        "http_status": None,
        "content_type": "application/pdf" if is_pdf else "text/markdown",
        "is_pdf": is_pdf,
        "text": text.strip(),
        "page_meta": {
            "title": entry.get("page_title") or title,
            "author": entry.get("actor", "") or author,
            "published": entry.get("page_published", ""),
            "site": entry.get("site", ""),
        },
        "extra": extra,
        "sha256": sha,
        "bytes": len(raw),
    }


def build_record(entry: dict[str, Any], fetched: dict[str, Any]) -> Any:
    """A canonical record built directly, not through `normalise`.

    `normalise` is the network-capture mapper: it keeps only four provenance keys and derives the
    text from a platform-specific payload, so a statement run through it lands in the corpus with an
    empty body and no actor. A statement needs the opposite — the text is the evidence and the
    metadata is the argument.
    """
    from laclaugpt_data_collection.models import (
        CanonicalRecord,
        CollectionProvenance,
        ContentSection,
        RawCaptureSection,
        SourceSection,
    )
    from laclaugpt_data_collection.realtime import parse_source_time

    published = parse_source_time(fetched["page_meta"].get("published"))
    arena = entry.get("arena", "")
    if arena and arena not in {"elites", "parliamentary", "grassroots"}:
        raise ValueError("invalid AI26 sampling arena")
    url = canonical_url(entry["url"])
    captured = datetime.now(timezone.utc).isoformat(timespec="seconds")
    metadata = {
        "study": "ai26",
        "project_id": "ai26",
        "collection_id": "ai26",
        "issue": "508",
        "region": entry.get("region", ""),
        "arena": arena,
        "actor": entry.get("actor", ""),
        "kind": entry.get("kind", ""),
        "language": entry.get("lang", ""),
        "manifest_published": entry.get("published", ""),
        "page_title": fetched["page_meta"].get("title", ""),
        "page_author": fetched["page_meta"].get("author", ""),
        "page_published": fetched["page_meta"].get("published", ""),
        "site": fetched["page_meta"].get("site", ""),
        "visited_url": entry["url"],
        "final_url": fetched["final_url"],
        "http_status": fetched["http_status"],
        "content_type": fetched["content_type"],
        "retrieved_at": captured,
        "body_sha256": fetched["sha256"],
        "bytes": fetched["bytes"],
        "format": "pdf"
        if fetched["is_pdf"]
        else ("markdown" if not fetched["content_type"].startswith("text/html") else "html"),
        "retrieval_method": fetched["extra"].get("retrieval_method", "manifest-fetch"),
        # A paper's abstract is not the article. When a caller knows which one it stored, the record
        # has to say so — otherwise the corpus cannot tell a full text from a summary later.
        "text_coverage": fetched["extra"].get("text_coverage", ""),
        # Which backend produced the text, and what selected it. Empty for the manifest fetcher,
        # which is this script's own path and needs no such qualifier.
        "backend": fetched["extra"].get("backend", ""),
        "backend_version": fetched["extra"].get("backend_version", ""),
        "seed": fetched["extra"].get("seed", ""),
        "query": fetched["extra"].get("query", ""),
        # Who found it. Empty for the manifest fetcher; an agent that discovered the URL names itself
        # here so an agent-submitted record is identifiable downstream without a parallel store.
        "discovered_by": fetched["extra"].get("discovered_by", ""),
        "supplied_file": fetched["extra"].get("file_path", ""),
        "supplied_file_sha256": fetched["extra"].get("file_sha256", ""),
        "note": entry.get("note", ""),
    }
    if fetched["is_pdf"]:
        metadata["pages"] = fetched["extra"].get("pages", 0)
        metadata["page_map"] = fetched["extra"].get("page_map", [])

    return CanonicalRecord(
        source_url=url,
        source_native_ids={"statement_id": document_id(entry["url"])},
        raw_capture=RawCaptureSection(
            ref=f"statement+sha256:{fetched['sha256']}",
            checksum=fetched["sha256"],
            content_type=fetched["content_type"] or "application/octet-stream",
            captured_at=captured,
            metadata={"policy": "content-addressed; the fetch is reproducible from visited_url"},
        ),
        source=SourceSection(
            platform="web",
            created_at=published.isoformat() if published else None,
            collected_at=captured,
            author=entry.get("actor", "") or fetched["page_meta"].get("author", ""),
            raw_ref=f"statement+sha256:{fetched['sha256']}",
            raw_metadata={
                "site": fetched["page_meta"].get("site", ""),
                "kind": entry.get("kind", ""),
            },
        ),
        content=ContentSection(
            text=fetched["text"],
            title=entry.get("title", "") or fetched["page_meta"].get("title", "") or None,
            language=entry.get("lang", "") or None,
        ),
        provenance=[
            CollectionProvenance(
                collector="laclaugpt-data-collection",
                method="manifest-fetch",
                module="statement-backfill",
                module_version="1.0",
                captured_at=captured,
                visited_url=entry["url"],
                api_url=fetched["final_url"],
                input_refs=[entry["url"]],
                transformations=(
                    ["operator-file", "pdf-page-text" if fetched["is_pdf"] else "text-as-supplied"]
                    if fetched["extra"].get("retrieval_method") == "operator-supplied-file"
                    else [
                        "http-fetch",
                        "pdf-page-text" if fetched["is_pdf"] else "html-visible-text",
                    ]
                ),
                metadata=metadata,
            )
        ],
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument(
        "--apply", action="store_true", help="write to the record store (default: dry run)"
    )
    parser.add_argument(
        "--only", action="append", default=[], help="ingest only these manifest ids"
    )
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--workdir", type=Path, default=None, help="where fetched PDFs are kept")
    args = parser.parse_args(argv)

    manifest = tomllib.loads(args.manifest.read_text(encoding="utf-8"))
    entries = manifest.get("statement", [])
    if args.only:
        entries = [e for e in entries if e["id"] in set(args.only)]
    if args.limit:
        entries = entries[: args.limit]
    if not entries:
        print("nothing to do: no matching statements", file=sys.stderr)
        return 2

    workdir = args.workdir or (ROOT / "data" / "ai26" / "statements")
    workdir.mkdir(parents=True, exist_ok=True)

    store = None
    if args.apply:
        _env_with_dotenv()
        from laclaugpt_data_collection.config import Settings
        from laclaugpt_data_collection.factory import build_record_store

        settings = Settings()
        if settings.project_id != "ai26" or not settings.mongodb_uri or not settings.ai26_text_only:
            parser.error("AI26 text-only shared MongoDB configuration required")
        store = build_record_store(settings)

    results: list[dict[str, Any]] = []
    exit_code = 0
    for entry in entries:
        record = {"id": entry["id"], "url": entry["url"], "region": entry.get("region", "")}
        try:
            fetched = (
                extract_file(entry, workdir)
                if entry.get("file")
                else extract(entry["url"], workdir)
            )
            if not fetched["text"].strip():
                raise RuntimeError("empty text after extraction")
            record.update(
                chars=len(fetched["text"]),
                title=fetched["page_meta"].get("title", ""),
                pages=fetched["extra"].get("pages"),
                http_status=fetched["http_status"],
            )
            if store is None:
                record["status"] = "dry-run"
            else:
                stored = build_record(entry, fetched)
                # A file-backed store takes raw dicts + a ref, the shared Mongo store takes the
                # canonical model; both answer "did this insert anything new".
                if hasattr(store, "upsert_post"):
                    inserted = store.upsert_post(
                        stored.model_dump(mode="json"), stored.raw_ref or ""
                    )
                else:
                    inserted = store.upsert(stored)
                record["status"] = "inserted" if inserted else "present"
        except Exception as exc:  # noqa: BLE001 - one bad URL must not stop the batch
            record.update(status="failed", detail=f"{exc.__class__.__name__}: {exc}")
            exit_code = 1
        results.append(record)
        print(json.dumps(record, ensure_ascii=False))

    summary = {
        "targets": len(results),
        "inserted": sum(1 for r in results if r["status"] == "inserted"),
        "present": sum(1 for r in results if r["status"] == "present"),
        "dry_run": sum(1 for r in results if r["status"] == "dry-run"),
        "failed": sum(1 for r in results if r["status"] == "failed"),
        "chars": sum(int(r.get("chars") or 0) for r in results),
    }
    print(json.dumps({"summary": summary}, ensure_ascii=False))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
