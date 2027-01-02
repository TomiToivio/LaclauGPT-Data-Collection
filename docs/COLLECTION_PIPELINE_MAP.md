# Collection Pipeline Map — LaclauGPT Data Collection

> For researchers: "How does data enter the system? What checks happen at each step?"
> Generated as documentation improvement for issue #819 / issue #421.

---

## Overview Diagram

```
Sources (RSS feeds, APIs, websites, social media)
  │
  ▼
┌─────────────────────────────────────────┐
│  Capture Server                         │
│  - Polls configured sources             │
│  - Normalizes incoming records          │
│  - Validates required fields            │
│  - Deduplicates against existing data   │
└──────────────┬──────────────────────────┘
               │
               ▼
┌─────────────────────────────────────────┐
│  Validation & Staging                   │
│  - Field-level validation (models.py)   │
│  - Media download + metadata extraction │
│  - Content encoding normalization       │
└──────────────┬──────────────────────────┘
               │
               ▼
┌─────────────────────────────────────────┐
│  Handoff to Analysis                    │
│  - Build handoff payload                │
│  - Store final record in Mongo          │
│  - Publish to Redis stream              │
└─────────────────────────────────────────┘
```

## Entry Points — Where Each Task Begins

### 1. Source Configuration

| File | Function/Module | Purpose | Input | Output |
|------|-----------------|---------|-------|--------|
| `src/laclaugpt_data_collection/config.py` | — | Defines source registry, polling intervals, filters | YAML config files | In-memory source list |
| `src/laclaugpt_data_collection/capture_server.py` | `capture_record(source_id)` | Single-source capture worker | Source ID from config | Raw scraped/parsed record |
| `src/laclaugpt_data_collection/capture_server.py` | `run_all_sources()` | Orchestrates polling all configured sources | Config | Batch of new records |

**Research question answered:** *"How do we know which sources to collect?"* → Source registry in YAML defines URL, type, interval, and selection filters. Add/remove sources by editing config.

### 2. Field Validation & Normalization

| File | Function/Module | Purpose | Input | Output |
|------|-----------------|---------|-------|--------|
| `src/laclaugpt_data_collection/models.py` | `field_validator(record_dict)` | Validates and normalizes all fields on a record | Raw record dict | Validated/normalized record dict |
| `src/laclaugpt_data_collection/staging/__init__.py` | — | Media handling (download, validate, store artifacts) | URLs, raw content | Local file paths + metadata |

**Research question answered:** *"What fields must every record have?"* → See `Record` model in `models.py`. Every record needs: `source_url`, `timestamp`, `text_content`.

### 3. Deduplication & Storage

| File | Function/Module | Purpose | Input | Output |
|------|-----------------|---------|-------|--------|
| `src/laclaugpt_data_collection/handoff.py` | `build_handoff(records, analysis_dir)` | Creates analysis-ready batch with metadata | Records ready for handoff | Structured JSON + reference links |
| `src/laclaugpt_data_collection/storage.py` | `MongoStore.write(record)` | Persists individual record to MongoDB | Validated record | DB acknowledgment + stored record ID |

**Research question answered:** *"Why was this included/excluded from analysis?"* → Deduplication logic in `handoff.py` checks existing collection; only truly new records proceed.

### 4. Real-time Processing (Redis Streams)

| File | Function/Module | Purpose | Input | Output |
|------|-----------------|---------|-------|--------|
| `src/laclaugpt_data_collection/stream_consumer.py` | `consume_from_redis(group_name)` | Consumes newly captured records from Redis stream | Redis connection params | Records dispatched to analysis pipeline |

## Privacy-by-Design Principles

1. **Minimize retention**: Only keep what's needed for analysis. Archive old records to S3.
2. **Source attribution**: Every record carries its original `source_url` and timestamp.
3. **Platform distinction**: Platform-specific data (Twitter API tokens, Telegram session keys) never stored in analysis records.
4. **EP24 confidentiality**: University-protected EP24 data NEVER enters public repos or dashboards.

## Research Verification Checklist

Before running analysis on collected data, verify:
- [ ] Every record has a unique `source_url`
- [ ] Timestamps are ISO 8601 format and within expected range
- [ ] Text content is non-empty and ≥ minimum length threshold
- [ ] No duplicate records across collections (dedup confirmed)
- [ ] Media attachments have valid MIME types and pass virus scan (if applicable)

## Testing

Run tests from repository root:
```bash
python -m pytest tests/ -v --tb=short
```

Focus areas:
- `tests/test_models_*` — Field validation edge cases
- `tests/test_capture_*` — Source polling and parsing correctness
- `tests/test_storage_*` — Write/read roundtrip integrity
- `tests/test_deduplication_*` — Duplicate detection accuracy
