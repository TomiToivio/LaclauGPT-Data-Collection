# Unified topical tags (#324)

One corpus, tagged rather than partitioned. Tags are **topical, not temporal**: `AI` is AI content from
anywhere, `HU` is Hungarian politics, `EU` is European politics (renamed from EP24). Year suffixes are gone.

The taxonomy itself is private configuration: `LaclauGPT-Private/config/shared/unified-tags.yaml`, the
machine-readable twin of `docs/UNIFIED_TAG_MODEL.md`. This repository ships the **mechanism**; it never
carries the private source list.

## Using it

```python
from laclaugpt_data_collection.unified_tags import load_taxonomy, apply_tags

taxonomy = load_taxonomy(os.environ["LACLAUGPT_UNIFIED_TAGS"])
apply_tags(record, countries=["FI"], ai_relevant=True, taxonomy=taxonomy)
```

`apply_tags` writes `record.tags` (sorted, multi-valued) and `record.tag_evidence` (one row per rule that
fired) and stamps `record.legacy["sensitivity_tier"]`. Both fields are optional in
`schemas/research-record.schema.json`, so older records stay valid.

## The rules that are easy to get wrong

- **A language is not a place.** Finnish always adds `FI` and Hungarian always adds `HU`, whatever the
  topic. Portuguese and Spanish are shared: they never create `BR` or `VE`; they only confirm a country
  that other evidence already established.
- **`EU` accompanies a member state; it does not replace it.** Li Andersson on AI in Finland is
  `FI + AI + EU`. European geography alone is not membership: a Swiss item is European and not EU.
- **`AI` is independent** of language, country and political relevance.
- **Legacy collection names stay on the record** (`legacy.collection`, and inside `sources[]`) for
  provenance; the tag says what the material is about.
- **Unknown acquisition method is sensitive** until reviewed. Treating restricted material as normal is the
  one error a later stage cannot undo.

## Not done here

Tag-aware aggregation in Data Analysis, the tag selector in Data Visualization, and the migration of
existing records are separate increments. Nothing here writes to a database or starts a collector.
