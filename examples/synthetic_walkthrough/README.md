# Synthetic collection walkthrough

One invented RSS entry, run through the same functions a live collector uses, with no network.
From the repository root:

```bash
PYTHONPATH=src python examples/synthetic_walkthrough/collect_one_record.py
```

Expected output (deterministic; the dedup hash is the SHA-256 of the synthetic entry's id):

```text
acquired: platform=rss language=en
completeness: feed_excerpt chars=87
timestamp: Fri, 02 Jan 2027 08:15:00 +0000
dedup_key: rss a8df87a6e370220070d8fa06f6850c561069ec7fa8f07a3596d9fd779f30df87
storage: first_insert=True duplicate_insert=False rows=1
handoff: status=ready reason=source_ready published_at=2027-01-02T08:15:00+00:00
excluded: status=excluded reason=missing_source_publication_time
```

What each line shows:

- **acquired** — `collectors/rss.py::_entry_to_record` maps the entry; language is detected from the text, not guessed from the feed.
- **completeness** — the feed carries only a summary, so the record is marked `feed_excerpt`, never full text (#450).
- **timestamp** — the publisher's date is parsed; the missing-date twin in the same script is *not* given a collection time instead.
- **dedup_key** — `normalize.py::dedup_key` is `(platform, document_id)`; a repeated capture has the same key.
- **storage** — `storage/local.py::SQLiteRecordStore.upsert` inserts once and refuses the duplicate: one row.
- **handoff** — `handoff.py::build_handoff` returns `ready` with a `published_at` for the dated item.
- **excluded** — the undated item is `excluded` with `missing_source_publication_time` instead of silently disappearing.
