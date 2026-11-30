#!/usr/bin/env python3
"""Collect AI-relevant papers into the AI26 corpus as text, without object storage.

AI26 needs the scholarly layer as much as the press-release layer: social science and humanities
work on AI, and the technical papers that are themselves part of the discourse. The blocker was
never the discovery APIs — OpenAlex and arXiv are free — it was that the existing paper path treats
the PDF as *media*, which means an object store (Allas/S3) and a binary to keep, verify and pay for.

A paper's evidence is its text plus its identity. So this reads the bytes, converts them to text in
process, records the page map for PDFs, and stores the text. The PDF is not kept: `body_sha256` names
exactly which bytes produced the text, so the fetch is reproducible and nothing silently drifts.

Honesty rules this enforces rather than hopes for:

* full text where the paper is open access and the PDF is reachable;
* otherwise the abstract, with `text_coverage = "abstract_only"` in the record — an abstract is not
  the article, and the difference has to be visible to anyone analysing the corpus later;
* nothing behind a paywall is fetched, and no access control is bypassed;
* the canonical identity is the DOI (or the arXiv abs page), never the PDF URL.

Dry run by default.

    python scripts/backfill_ai26_papers.py --manifest data/config/ai26_papers.toml
    python scripts/backfill_ai26_papers.py --manifest ... --apply --only ssh_ai_political_economy
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import sys
import tempfile
import tomllib
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
USER_AGENT = "LaclauGPT-AI26-paper-backfill/1.0 (+research; contact: tomi.toivio@helsinki.fi)"
OPENALEX = "https://api.openalex.org/works"
ARXIV = "http://export.arxiv.org/api/query"
SELECT = (
    "id,doi,title,publication_year,publication_date,authorships,language,"
    "open_access,best_oa_location,primary_location,abstract_inverted_index"
)


def _statements_module():
    """The statement backfill already knows how to make a canonical record from a fetched text."""
    path = ROOT / "scripts" / "backfill_ai26_statements.py"
    spec = importlib.util.spec_from_file_location("backfill_statements", path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    sys.modules["backfill_statements"] = module
    spec.loader.exec_module(module)
    return module


statements = _statements_module()


def fetch(url: str, *, timeout: int = 60) -> tuple[int, str, bytes]:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - public APIs
        return response.status, response.headers.get("Content-Type", ""), response.read()


def abstract_from_inverted_index(index: Any) -> str:
    """OpenAlex ships abstracts as ``{word: [positions]}``; this is the documented reconstruction."""
    if not isinstance(index, dict) or not index:
        return ""
    positions: dict[int, str] = {}
    for word, spots in index.items():
        for spot in spots or []:
            positions[int(spot)] = str(word)
    return " ".join(positions[key] for key in sorted(positions))


def openalex_candidates(query: dict[str, Any]) -> list[dict[str, Any]]:
    params = {
        "search": str(query["query"]),
        "per-page": str(int(query.get("max_results", 20))),
        "select": SELECT,
        "mailto": "tomi.toivio@helsinki.fi",
    }
    year_from = query.get("year_from")
    if year_from:
        # OpenAlex rejects `>=` with a 400 ("must be a number"); the strict comparator is the documented
        # form, so `year_from` is expressed as "greater than the previous year".
        params["filter"] = f"publication_year:>{int(year_from) - 1}"
    url = f"{OPENALEX}?{urllib.parse.urlencode(params)}"
    status, _, body = fetch(url)
    if status != 200:
        raise RuntimeError(f"openalex HTTP {status}")
    payload = json.loads(body)
    out: list[dict[str, Any]] = []
    for work in payload.get("results", []):
        doi = str(work.get("doi") or "").strip()
        canonical = doi or str(work.get("id") or "")
        if not canonical:
            continue
        best = work.get("best_oa_location") or {}
        primary = work.get("primary_location") or {}
        out.append(
            {
                "canonical_url": canonical,
                "title": str(work.get("title") or "").strip(),
                "published": str(
                    work.get("publication_date") or work.get("publication_year") or ""
                ),
                "language": str(work.get("language") or "").strip(),
                "authors": [
                    str((entry.get("author") or {}).get("display_name") or "")
                    for entry in work.get("authorships") or []
                ],
                "pdf_url": str(best.get("pdf_url") or primary.get("pdf_url") or ""),
                "landing_url": str(
                    best.get("landing_page_url") or primary.get("landing_page_url") or ""
                ),
                "abstract": abstract_from_inverted_index(work.get("abstract_inverted_index")),
                "is_oa": bool((work.get("open_access") or {}).get("is_oa")),
            }
        )
    return out


def arxiv_candidates(query: dict[str, Any]) -> list[dict[str, Any]]:
    params = {
        "search_query": str(query["query"]),
        "start": "0",
        "max_results": str(int(query.get("max_results", 20))),
        "sortBy": "submittedDate",
        "sortOrder": "descending",
    }
    status, _, body = fetch(f"{ARXIV}?{urllib.parse.urlencode(params)}")
    if status != 200:
        raise RuntimeError(f"arxiv HTTP {status}")
    ns = {"a": "http://www.w3.org/2005/Atom"}
    out: list[dict[str, Any]] = []
    for entry in ET.fromstring(body).findall("a:entry", ns):
        identifier = (entry.findtext("a:id", default="", namespaces=ns) or "").strip()
        if not identifier:
            continue
        paper_id = identifier.rstrip("/").rsplit("/", 1)[-1]
        out.append(
            {
                "canonical_url": f"https://arxiv.org/abs/{paper_id}",
                "title": " ".join(
                    (entry.findtext("a:title", default="", namespaces=ns) or "").split()
                ),
                "published": (entry.findtext("a:published", default="", namespaces=ns) or "")[:10],
                "language": "en",
                "authors": [
                    (author.findtext("a:name", default="", namespaces=ns) or "").strip()
                    for author in entry.findall("a:author", ns)
                ],
                "pdf_url": f"https://arxiv.org/pdf/{paper_id}",
                "landing_url": f"https://arxiv.org/abs/{paper_id}",
                "abstract": " ".join(
                    (entry.findtext("a:summary", default="", namespaces=ns) or "").split()
                ),
                "is_oa": True,
            }
        )
    return out


def fetched_for(candidate: dict[str, Any], *, coverage_preference: str) -> dict[str, Any]:
    """Turn one candidate into the shape the canonical builder expects, text-only.

    Full text when an open-access PDF is reachable; otherwise the abstract, labelled as such. The PDF
    bytes are hashed and dropped: `body_sha256` is what makes the text reproducible.
    """
    text, coverage, sha, size, pages, page_map, http_status = (
        "",
        "abstract_only",
        "",
        0,
        0,
        [],
        None,
    )
    pdf_url = str(candidate.get("pdf_url") or "")
    if coverage_preference != "abstract" and pdf_url:
        try:
            http_status, content_type, body = fetch(pdf_url, timeout=120)
            if body[:4] == b"%PDF" or "pdf" in content_type.casefold():
                with tempfile.TemporaryDirectory() as tmp:
                    extracted, extra = statements._pdf_text(body, Path(tmp) / "paper.pdf")
                if extracted.strip():
                    text = extracted.strip()
                    coverage, sha, size = "full_text", hashlib.sha256(body).hexdigest(), len(body)
                    pages = int(extra.get("pages", 0) or 0)
                    page_map = extra.get("page_map", []) or []
                else:
                    http_status = None
        except Exception:  # noqa: BLE001 - a broken PDF link falls back to the abstract, visibly
            http_status = None
    if not text:
        text = str(candidate.get("abstract") or "").strip()
        coverage = "abstract_only"
        sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
        size = len(text.encode("utf-8"))
    authors = [name for name in candidate.get("authors") or [] if name]
    return {
        "final_url": candidate["canonical_url"],
        "http_status": http_status,
        "content_type": "application/pdf" if coverage == "full_text" else "text/plain",
        "is_pdf": coverage == "full_text" and bool(page_map),
        "text": text,
        "page_meta": {
            "title": candidate.get("title", ""),
            "author": ", ".join(authors),
            "published": candidate.get("published", ""),
            "site": urllib.parse.urlparse(
                candidate.get("landing_url") or candidate["canonical_url"]
            ).netloc,
        },
        "extra": {
            "pages": pages,
            "page_map": page_map,
            "retrieval_method": "open-access-pdf" if coverage == "full_text" else "abstract-only",
            "text_coverage": coverage,
            "pdf_url": pdf_url if coverage == "full_text" else "",
            "landing_url": candidate.get("landing_url", ""),
        },
        "sha256": sha,
        "bytes": size,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--apply", action="store_true", help="write to the record store")
    parser.add_argument("--only", action="append", default=[], help="ingest only these query names")
    args = parser.parse_args(argv)

    manifest = tomllib.loads(args.manifest.read_text(encoding="utf-8"))
    queries = manifest.get("query", [])
    if args.only:
        queries = [query for query in queries if query["name"] in set(args.only)]
    if not queries:
        print("nothing to do: no matching queries", file=sys.stderr)
        return 2

    store = None
    if args.apply:
        statements._env_with_dotenv()
        from laclaugpt_data_collection.config import Settings
        from laclaugpt_data_collection.factory import build_record_store

        store = build_record_store(Settings())

    results: list[dict[str, Any]] = []
    for query in queries:
        service = str(query.get("service", "openalex")).casefold()
        discover = arxiv_candidates if service == "arxiv" else openalex_candidates
        try:
            candidates = discover(query)
        except Exception as exc:  # noqa: BLE001 - a dead API must not stop the other strand
            results.append(
                {"query": query["name"], "status": "discovery_failed", "detail": str(exc)[:200]}
            )
            print(json.dumps(results[-1], ensure_ascii=False))
            continue
        for candidate in candidates:
            entry = {
                "id": f"{query['name']}:{candidate['canonical_url'].rsplit('/', 1)[-1][:40]}",
                "url": candidate["canonical_url"],
                "title": candidate.get("title", ""),
                "actor": (candidate.get("authors") or [""])[0],
                "lang": candidate.get("language") or query.get("lang", ""),
                "region": query.get("region", ""),
                "arena": query.get("arena", ""),
                "kind": "paper",
                "published": candidate.get("published", ""),
                "note": f"discovered by {service} query {query['name']!r}",
            }
            record = {"id": entry["id"], "url": entry["url"]}
            try:
                fetched = fetched_for(
                    candidate, coverage_preference=str(query.get("coverage", "full_text"))
                )
                if not fetched["text"].strip():
                    raise RuntimeError("no text: neither the PDF nor an abstract was available")
                record.update(
                    chars=len(fetched["text"]),
                    coverage=fetched["extra"]["text_coverage"],
                    title=fetched["page_meta"]["title"],
                    published=fetched["page_meta"]["published"],
                )
                if store is None:
                    record["status"] = "dry-run"
                else:
                    stored = statements.build_record(entry, fetched)
                    inserted = store.upsert(stored)
                    record["status"] = "inserted" if inserted else "present"
            except Exception as exc:  # noqa: BLE001 - one bad paper must not stop the batch
                record.update(status="failed", detail=f"{exc.__class__.__name__}: {str(exc)[:160]}")
            results.append(record)
            print(json.dumps(record, ensure_ascii=False))

    summary = {
        "targets": len(results),
        "inserted": sum(1 for r in results if r["status"] == "inserted"),
        "present": sum(1 for r in results if r["status"] == "present"),
        "dry_run": sum(1 for r in results if r["status"] == "dry-run"),
        "failed": sum(1 for r in results if r["status"] == "failed"),
        "full_text": sum(1 for r in results if r.get("coverage") == "full_text"),
        "abstract_only": sum(1 for r in results if r.get("coverage") == "abstract_only"),
        "chars": sum(int(r.get("chars", 0)) for r in results),
    }
    print(json.dumps({"summary": summary}, ensure_ascii=False))
    return 0 if summary["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
