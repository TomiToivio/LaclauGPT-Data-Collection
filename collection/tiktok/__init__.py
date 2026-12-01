"""TikTok collector v2 — an isolated, simplified collection path (#581).

This package is deliberately separate from ``laclaugpt_data_collection``'s existing collectors. It
writes the frozen sixteen-field schema into one collection, archives media immediately, and hands
records to analysis — and it does nothing else. Nothing in here changes, imports or migrates the
legacy pipeline.

Layout:

* ``schema.py``   — the frozen contract, and the validator that refuses anything else;
* ``database.py`` — one collection, three indexes, atomic upserts, state fields with single owners;
* ``scraper.py``  — the existing TikTok parser's output, mapped onto the sixteen fields;
* ``download.py`` — immediate download, verified upload, no claim before verification;
* ``ingest.py``   — the entry point that ties one captured payload together;
* ``handoff.py``  — copy to analysis, then flag; safe to re-run after a crash;
* ``cron/``       — the two recovery/handoff jobs, one minute apart by default;
* ``tiktok.toml`` — the settings file a researcher edits.
"""
