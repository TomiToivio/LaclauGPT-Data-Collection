"""The statement backfill must be re-runnable and must not invent identity (#508).

Two properties carry the whole tool: a statement's document id comes from its canonical URL, so a
re-run updates instead of duplicating, and nothing in the manifest is inferred from the page — the
page's own title, author and date are recorded *next to* what the manifest asserts, so a
disagreement between them stays visible instead of being silently resolved.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "backfill_ai26_statements.py"
_spec = importlib.util.spec_from_file_location("backfill_ai26_statements", _SCRIPT)
assert _spec and _spec.loader
backfill = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = backfill
_spec.loader.exec_module(backfill)


def test_the_document_id_is_stable_across_url_noise() -> None:
    base = backfill.document_id("https://vasemmisto.fi/a/b/")
    assert base == backfill.document_id("https://vasemmisto.fi/a/b")
    assert base == backfill.document_id("https://vasemmisto.fi/a/b#section-2")
    assert base.startswith("statement:")


def test_two_statements_never_share_an_id() -> None:
    one = backfill.document_id("https://www.ku.fi/artikkeli/5446006-x")
    two = backfill.document_id("https://www.ku.fi/artikkeli/5446312-y")
    assert one != two


def test_metadata_is_read_from_the_page_but_never_trusted_blindly() -> None:
    html = """
    <html><head>
      <title>Fallback title</title>
      <meta property="og:title" content="Page title">
      <meta name="author" content="Page Author">
      <meta property="article:published_time" content="2026-08-27T10:00:00Z">
      <meta property="og:site_name" content="Vasemmisto">
    </head><body><p>text</p></body></html>
    """
    meta = backfill._meta(html)
    assert meta["title"] == "Page title"
    assert meta["author"] == "Page Author"
    assert meta["published"] == "2026-08-27T10:00:00Z"
    assert meta["site"] == "Vasemmisto"
