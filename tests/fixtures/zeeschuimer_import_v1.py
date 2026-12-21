"""Synthetic Zeeschuimer-style NDJSON fixture — no real platform data.

The raw NDJSON lines live here as a module constant (the repository's public-tree
policy forbids tracking ``*.ndjson`` files, and this matches the existing
``*_synthetic.py`` fixture pattern). Tests write the text to a temporary file and
read it through :func:`read_external_records` so the real NDJSON parsing path is
exercised.

Format: one browser-capture envelope per line, as exported by the Zeeschuimer
capture extension; each envelope carries a ``platform``, the collection ``query``,
a ``timestamp_collected`` and a ``data`` object with source-specific fields.
"""

from __future__ import annotations

NDJSON_TEXT = """{"platform": "x", "query": "SYNTHETIC FIXTURE: governance debates", "timestamp_collected": 1789632600123, "data": {"rest_id": "fixture-zs-1", "url": "https://example.test/x/fixture-zs-1", "created_at": "2026-09-17T07:00:00Z", "username": "synthetic_user_one", "text": "SYNTHETIC FIXTURE: tekoälyä ja demokratiaa — żółw 🐢", "language": "fi", "media": ["https://example.test/media/fixture-zs-1.jpg"]}}
{"platform": "instagram", "query": "SYNTHETIC FIXTURE: governance debates", "timestamp_collected": 1789639800000, "data": {"rest_id": "fixture-zs-2", "url": "https://example.test/instagram/fixture-zs-2", "created_at": "2026-09-16T18:30:00Z", "username": "synthetic_user_two", "text": "SYNTHETIC FIXTURE: instagram capture with two media items", "language": "en", "media_urls": ["https://example.test/media/fixture-zs-2a.jpg", "https://example.test/media/fixture-zs-2b.jpg"]}}
{"platform": "x", "query": "SYNTHETIC FIXTURE: text-only capture", "timestamp_collected": 1789643400000, "data": {"rest_id": "fixture-zs-3", "url": "https://example.test/x/fixture-zs-3", "created_at": "2026-09-15T12:00:00Z", "username": "synthetic_user_three", "text": "SYNTHETIC FIXTURE: text-only post, no media attached"}}
"""