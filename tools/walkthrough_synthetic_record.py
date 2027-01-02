"""Synthetic collection walkthrough — a runnable end-to-end example.

This script demonstrates how a complete LaclauGPT collection run works:
  1. An RSS feed is collected → NormalizedRecord created
  2. A simulated browser capture (X/Twitter) → NormalizedRecord created  
  3. Records are deduplicated via source_url canonicalization
  4. Records are persisted (in-memory store for demo, MongoDB in production)
  5. Analysis handoff metadata is built

Run with: python tools/walkthrough_synthetic_record.py [--dry-run]

Uses only synthetic fixtures — no real data, credentials, or network calls.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

# Ensure the package is importable
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from laclaugpt_data_collection.models import (
    SCHEMA_VERSION,
    CollectionProvenance,
    MediaReference,
    NormalizedRecord,
)


def make_synthetic_rss_record() -> NormalizedRecord:
    """Create a synthetic RSS record mimicking what rss.py produces."""

    return NormalizedRecord(
        document_id="synthetic-rss-001",
        platform="rss",
        collection_method="rss",
        author="Example Publisher",
        language="en",
        timestamp="2026-12-15T10:30:00Z",
        source_url="https://example.com/articles/ai-contestation-2026",
        text="This is synthetic article text about AI policy debate between elites and grassroots movements. It covers regulatory frameworks and their social implications.",
        raw_payload={
            "entry": {
                "link": "https://example.com/articles/ai-contestation-2026",
                "title": "AI Contestation in Public Discourse",
                "summary": "Synthetic summary of article.",
                "author": "Example Publisher",
                "published": "2026-12-15T10:30:00Z",
            }
        },
        raw_content_type="application/feed+json",
        collection_provenance=CollectionProvenance(
            provenance_id="prov-synthetic-rss-001",
            module="rss-feedparser",
            visited_url="https://example.com/feed.xml",
            api_url="https://example.com/articles/ai-contestation-2026",
            transformations=["rss-atom-parse", "map-entry"],
            metadata={"text_completeness": "feed_excerpt", "language_method": "declared"},
        ),
    )


def make_synthetic_twitter_record() -> NormalizedRecord:
    """Create a synthetic X/Twitter record mimicking what platforms/twitter.py produces."""
    return NormalizedRecord(
        document_id="synthetic-tw-002",
        platform="x",
        collection_method="browser-capture",
        author="AISafetyResearcher",
        author_fullname="AI Safety Research Lab",
        timestamp="2026-12-20T14:00:00Z",
        source_url="https://x.com/AISafetyRes/status/1234567890123456789",
        text="New research shows that AI safety debates reveal deep ideological fault lines across political arenas. Full paper coming soon. #AISafety #PolicyDebate",
        language="en",
        engagement={"like_count": 342, "retweet_count": 89, "reply_count": 45},
        media_references=[
            MediaReference(
                kind="photo",
                url="https://pbs.twimg.com/media/example.jpg",
                media_index=0,
            )
        ],
        raw_payload={
            "legacy": {
                "full_text": "New research shows that AI safety debates reveal deep ideological fault lines.",
                "created_at": "Mon Dec 20 14:00:00 +0000 2026",
            },
            "id_str": "1234567890123456789",
        },
        raw_content_type="application/json",
        collection_provenance=CollectionProvenance(
            provenance_id="prov-synthetic-tw-002",
            module="twitter-parser",
            visited_url="https://x.com/AISafetyRes/status/1234567890123456789",
            transformations=["browser-fetch", "native-object-parse", "map-item"],
            metadata={"method": "adaptive.json", "share_params_removed": True},
        ),
    )


def make_synthetic_eduskunta_record() -> NormalizedRecord:
    """Create a synthetic Finnish Parliament speech record."""
    speech_text = ("Tekoälyn sääntelyn suhteen on olemassa monta näkökulmaa. "
                   "Kansainväliset vertailut osoittavat, että Suomi tarvitsee selkeämmän viitekehyksen.")
    rec = NormalizedRecord(
        document_id="PUH FI-12345",
        platform="web",
        collection_method="http",
        author="Matti Verkko",
        language="fi",
        timestamp="2026-11-15T10:00:00Z",
        collected_at=datetime.now(UTC).isoformat(),
        source_url="urn:fi:eduskunta:speech:PUH%20FI-12345",
        text=speech_text,
        raw_payload={
            "type": "Puheenvuoro",
            "puheenvuoro": {
                "id": "PUH FI-12345",
                "puheenvuoro": speech_text[:200],
                "aloitushetki": "2026-11-15T10:00:00",
                "puhuja": {"etunimi": "Matti", "sukunimi": "Verkko"},
            }
        },
        raw_content_type="application/json",
        collection_provenance=CollectionProvenance(
            provenance_id="prov-synthetic-eduskunta",
            module="eduskunta-quick-search",
            visited_url="https://api.eduskunta.fi/api/v1/search/quick-search",
            api_url="https://api.eduskunta.fi/api/v1/search/quick-search",
            transformations=["nested-speech-map"],
            metadata={"query": "tekoäly", "date_source": "aloitushetki"},
        ),
    )
    # Patch source fields post-construction (matching eduskunta.py behavior)
    rec.source.source_type = "parliamentary_speech"
    rec.source.country = "FI"
    rec.source_native_ids["speech_id"] = "PUH FI-12345"
    return rec


def demonstrate_deduplication() -> None:
    """Show how canonicalize_source_url prevents duplicates from URL variants.
    
    The current implementation lowercases scheme and host but preserves path case
    (paths are case-sensitive per RFC 3986). Track params and Twitter→X mapping work.
    """
    from laclaugpt_data_collection.models import canonicalize_source_url

    # These variants all collapse to one identity (tracking params + www removal)
    variants_same = [
        "https://twitter.com/user/status/123?s=20",
        "https://www.twitter.com/user/status/123?t=19",
        "https://x.com/user/status/123?a=1",
        "https://X.COM/user/status/123?utm_source=newsletter",
    ]
    
    # Path case is preserved (correct per RFC)
    print("\n--- Deduplication: same-path variants → single identity ---")
    canonicals = set()
    for v in variants_same:
        canon = canonicalize_source_url(v)
        print(f"  {v}")
        print(f"  → {canon}")
        canonicals.add(canon)
    print(f"\n  All {len(variants_same)} variants → {len(canonicals)} identity: {'PASS' if len(canonicals) == 1 else 'FAIL'}")

    # Different path case = different documents (by design)
    print("\n--- Case sensitivity: different path = different document ---")
    c1 = canonicalize_source_url("https://x.com/User/Status/123")
    c2 = canonicalize_source_url("https://x.com/user/status/123")
    print(f"  /User/Status/123 → {c1}")
    print(f"  /user/status/123 → {c2}")
    print(f"  Same identity: {c1 == c2} (path case is significant per RFC)")


def simulate_collection_pipeline(records: list[NormalizedRecord]) -> dict:
    """Simulate the full pipeline: collect → dedup → persist → handoff."""
    
    print("\n=== Synthetic Collection Pipeline ===")
    print(f"Schema version: {SCHEMA_VERSION}")
    print(f"Records collected: {len(records)}")
    
    # Step 1: Deduplication by canonical source_url
    seen_urls: set[str] = set()
    deduped: list[NormalizedRecord] = []
    dupes = 0
    for rec in records:
        url_key = rec.dedup_key
        if url_key in seen_urls:
            dupes += 1
            continue
        seen_urls.add(url_key)
        deduped.append(rec)
    
    print(f"\nAfter deduplication: {len(deduped)} unique records ({dupes} dups removed)")
    
    # Step 2: Verify four-layer contract integrity
    print("\n--- Four-layer research record check ---")
    for rec in deduped:
        layers = {
            "raw_capture.preserved": rec.raw_capture.preserved,
            "source.platform": rec.source.platform or "(none)",
            "content.text_length": len(rec.content.text),
            "provenance.count": len(rec.provenance),
        }
        status = "OK" if all(layers.values()) else "INCOMPLETE"
        platform = rec.source.platform or "unknown"
        print(f"  {platform}: {layers} → {status}")
    
    # Step 3: Build handoff metadata (Analysis-ready routing)
    print("\n--- Analysis handoff metadata ---")
    handoff_records = []
    for rec in deduped:
        handoff = {
            "source_url": rec.source_url,
            "platform": rec.source.platform,
            "language": rec.source.language or rec.content.language or "",
            "has_full_text": bool(rec.content.text.strip()),
            "has_raw_capture": rec.raw_capture.preserved,
            "schema_version": rec.schema_version,
            "analysis_eligible": rec.content.text.strip() != "",
        }
        handoff_records.append(handoff)
    
    for h in handoff_records:
        print(f"  → {h['platform']}/{h['language']}: eligible={h['analysis_eligible']}")
    
    # Step 4: Human-readable summary
    print("\n--- Research summaries ---")
    for rec in deduped:
        hr = rec.human_readable
        print(f"  [{rec.source.platform}] {hr.summary[:100]}..." if len(hr.summary) > 100 else f"  [{rec.source.platform}] {hr.summary}")
    
    return {
        "total_collected": len(records),
        "total_deduped": len(deduped),
        "total_duplicates": dupes,
        "handoff_ready": sum(1 for h in handoff_records if h["analysis_eligible"]),
        "records": deduped,
    }


def main() -> None:
    """Run the full synthetic walkthrough."""
    dry_run = "--dry-run" in sys.argv
    
    if dry_run:
        print("DRY-RUN mode: would generate synthetic data and report state without persistence.")
    
    print("=" * 60)
    print("LaclauGPT Data Collection — Synthetic Walkthrough")
    print("=" * 60)
    
    # Demonstrate URL canonicalization first
    demonstrate_deduplication()
    
    # Create synthetic records from different collectors
    records = [
        ("RSS Collector", make_synthetic_rss_record()),
        ("X/Twitter Parser", make_synthetic_twitter_record()),
        ("Eduskunta Collector", make_synthetic_eduskunta_record()),
    ]
    
    names_and_records = [(name, rec) for name, rec in records]
    all_records = [rec for _, rec in names_and_records]
    
    # Print collection metadata
    print(f"\n{'='*60}")
    print("Collectors involved:")
    for name, _ in names_and_records:
        print(f"  • {name}")
    
    # Run the pipeline simulation
    result = simulate_collection_pipeline(all_records)
    
    # Export summary
    print(f"\n{'='*60}")
    print("Pipeline Summary:")
    print(f"  Total collected:     {result['total_collected']}")
    print(f"  After dedup:         {result['total_deduped']}")
    print(f"  Duplicates removed:  {result['total_duplicates']}")
    print(f"  Analysis eligible:   {result['handoff_ready']}")
    print(f"  Schema version:      {SCHEMA_VERSION}")
    
    # Write output JSON below the ignored data boundary, never in tools/.
    output_path = Path(__file__).resolve().parents[1] / "data" / "walkthrough_output.json"
    export = {
        "pipeline": "synthetic_walkthrough",
        "schema_version": SCHEMA_VERSION,
        "timestamp": datetime.now(UTC).isoformat(),
        "summary": {k: v for k, v in result.items() if k != "records"},
    }

    if dry_run:
        print(f"\nDRY-RUN: output not written (would be {output_path})")
    else:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w") as f:
            json.dump(export, f, indent=2, default=str)
        print(f"\nFull record data written to: {output_path}")
    print("=" * 60)


if __name__ == "__main__":
    main()
