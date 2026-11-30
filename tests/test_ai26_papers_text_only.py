"""Papers enter AI26 as text, and the corpus says whether it holds the article or its abstract.

Synthetic data only; no network in these tests.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _papers():
    path = ROOT / "scripts" / "backfill_ai26_papers.py"
    spec = importlib.util.spec_from_file_location("backfill_papers", path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    sys.modules["backfill_papers"] = module
    spec.loader.exec_module(module)
    return module


papers = _papers()


def test_an_openalex_abstract_is_rebuilt_in_reading_order() -> None:
    index = {"The": [0], "cat": [1], "sits.": [2], "A": [3]}
    assert papers.abstract_from_inverted_index(index) == "The cat sits. A"
    assert papers.abstract_from_inverted_index(None) == ""
    assert papers.abstract_from_inverted_index({}) == ""


def test_an_unreachable_pdf_falls_back_to_the_abstract_and_says_so(monkeypatch) -> None:
    def broken(url, timeout=60):
        raise OSError("connection reset")

    monkeypatch.setattr(papers, "fetch", broken)
    candidate = {
        "canonical_url": "https://doi.org/10.0000/example",
        "title": "A paper",
        "published": "2026-01-01",
        "authors": ["A. Author"],
        "pdf_url": "https://example.invalid/paper.pdf",
        "landing_url": "https://example.invalid/landing",
        "abstract": "This is the abstract, not the article.",
        "is_oa": True,
    }
    fetched = papers.fetched_for(candidate, coverage_preference="full_text")
    assert fetched["text"] == "This is the abstract, not the article."
    assert fetched["extra"]["text_coverage"] == "abstract_only"
    assert fetched["extra"]["retrieval_method"] == "abstract-only"


def test_a_candidate_without_a_pdf_is_labelled_abstract_only() -> None:
    candidate = {
        "canonical_url": "https://doi.org/10.0000/paywalled",
        "title": "Closed access",
        "published": "2026-02-02",
        "authors": ["B. Author"],
        "pdf_url": "",
        "landing_url": "",
        "abstract": "Only the abstract is public.",
        "is_oa": False,
    }
    fetched = papers.fetched_for(candidate, coverage_preference="full_text")
    assert fetched["extra"]["text_coverage"] == "abstract_only"
    assert fetched["content_type"] == "text/plain"


def test_the_record_names_the_coverage_in_its_provenance() -> None:
    stored = papers.statements.build_record(
        {
            "id": "q:1",
            "url": "https://doi.org/10.0000/example",
            "title": "A paper",
            "actor": "A. Author",
            "lang": "en",
            "region": "international",
            "kind": "paper",
            "published": "2026-01-01",
        },
        {
            "final_url": "https://doi.org/10.0000/example",
            "http_status": 200,
            "content_type": "text/plain",
            "is_pdf": False,
            "text": "Only the abstract is public.",
            "page_meta": {
                "title": "A paper",
                "author": "A. Author",
                "published": "2026-01-01",
                "site": "doi.org",
            },
            "extra": {"retrieval_method": "abstract-only", "text_coverage": "abstract_only"},
            "sha256": "0" * 64,
            "bytes": 30,
        },
    )
    metadata = stored.provenance[0].metadata
    assert metadata["text_coverage"] == "abstract_only"
    assert metadata["retrieval_method"] == "abstract-only"
    assert metadata["kind"] == "paper"
