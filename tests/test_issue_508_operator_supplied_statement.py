"""A statement the publisher will not serve to an automated client still belongs in the manifest.

The file route is the honest one: the text is read exactly as the operator wrote it, the checksum
travels with the record, and the provenance says `operator-supplied-file` rather than pretending a
live fetch happened. These tests use synthetic files only.
"""

from __future__ import annotations

import hashlib
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _backfill():
    path = ROOT / "scripts" / "backfill_ai26_statements.py"
    spec = importlib.util.spec_from_file_location("backfill_statements", path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    sys.modules["backfill_statements"] = module
    spec.loader.exec_module(module)
    return module


backfill = _backfill()

ENTRY = {
    "id": "intl-example-2026-file",
    "url": "https://example.invalid/article",
    "actor": "Example Author",
    "lang": "en",
    "region": "international",
    "kind": "academic",
    "published": "2026",
}


def test_a_supplied_file_is_read_with_its_checksum(tmp_path: Path) -> None:
    article = tmp_path / "ARTICLE.md"
    body = "# A title the page states itself\n\nFirst paragraph of the argument.\n\nSecond paragraph.\n"
    article.write_text(body, encoding="utf-8")

    fetched = backfill.extract_file({**ENTRY, "file": str(article)}, tmp_path)

    assert fetched["text"].startswith("# A title")
    assert fetched["sha256"] == hashlib.sha256(body.encode("utf-8")).hexdigest()
    assert fetched["bytes"] == len(body.encode("utf-8"))
    assert fetched["extra"]["retrieval_method"] == "operator-supplied-file"
    assert fetched["extra"]["file_path"] == str(article)
    assert fetched["page_meta"]["title"] == "A title the page states itself"


def test_a_missing_supplied_file_fails_loudly(tmp_path: Path) -> None:
    try:
        backfill.extract_file({**ENTRY, "file": str(tmp_path / "absent.md")}, tmp_path)
    except FileNotFoundError as exc:
        assert "absent.md" in str(exc)
    else:  # pragma: no cover - silently inventing text is the failure this guards
        raise AssertionError("a missing file was treated as a readable statement")


def test_the_record_says_the_text_came_from_a_file(tmp_path: Path) -> None:
    article = tmp_path / "ARTICLE.md"
    article.write_text("# Title\n\nBody text long enough to be a statement.\n", encoding="utf-8")
    fetched = backfill.extract_file({**ENTRY, "file": str(article)}, tmp_path)

    stored = backfill.build_record({**ENTRY, "file": str(article)}, fetched)
    provenance = stored.provenance[0]

    assert provenance.method == "manifest-fetch"
    assert provenance.metadata["retrieval_method"] == "operator-supplied-file"
    assert provenance.metadata["supplied_file"] == str(article)
    assert provenance.metadata["supplied_file_sha256"] == fetched["sha256"]
    assert provenance.transformations == ["operator-file", "text-as-supplied"]
    # The identity is still the canonical URL, never the local path.
    assert stored.source_url == "https://example.invalid/article"
    assert stored.source_native_ids["statement_id"].startswith("statement:")
