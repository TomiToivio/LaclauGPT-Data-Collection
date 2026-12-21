"""Synthetic 4CAT-style CSV fixture — no real platform data.

The raw CSV text lives here as a module constant (the repository's public-tree
policy forbids tracking ``*.csv`` files, and this matches the existing
``*_synthetic.py`` fixture pattern). Tests write the text to a temporary file and
read it through :func:`read_external_records` so the real CSV parsing path is
exercised.

Columns mirror a 4CAT dataset export sheet; the empty trailing media cell for the
second row is intentional and tests missing-field tolerance.
"""

from __future__ import annotations

CSV_TEXT = """id,platform,url,author,timestamp,collected_at,language,text,media,query
fourcat-fx-1,telegram,https://example.test/telegram/fourcat-fx-1,synthetic_author,2026-09-17T08:00:00Z,2026-09-17T08:05:00Z,fi,"SYNTHETIC FIXTURE: tekoälyä ja demokratiaa — żółw 🐢",https://example.test/media/fx-1.jpg,tekoäly
fourcat-fx-2,forum,https://example.test/forum/fourcat-fx-2,research_bot,2026-09-16T10:30:00Z,2026-09-17T09:00:00Z,en,"SYNTHETIC FIXTURE: english-only row without media",,governance
"""