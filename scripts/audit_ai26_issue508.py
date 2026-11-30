#!/usr/bin/env python3
"""Read-only reconciliation of all issue #508 leads against shared AI26 MongoDB."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from laclaugpt_data_collection.config import Settings
from laclaugpt_data_collection.models import canonicalize_source_url


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path,
                        default=Path("configs/studies/ai26.issue508.statements.json"))
    args = parser.parse_args()
    settings = Settings()
    if settings.project_id != "ai26" or not settings.mongodb_uri:
        parser.error("configured shared AI26 MongoDB required")
    from pymongo import MongoClient

    rows = json.loads(args.manifest.read_text(encoding="utf-8"))
    with MongoClient(settings.mongodb_uri, serverSelectionTimeoutMS=5000) as client:
        records = client[settings.mongodb_database]["ai26__records"]
        counts: dict[str, int] = {}
        for row in rows:
            url = canonicalize_source_url(row["url"])
            aliases = list({url, url.rstrip("/") + "/", row["url"]})
            query = {"project_id": "ai26", "collection_id": "ai26", "$or": [
                {"source_url": {"$in": aliases}},
                {"provenance.visited_url": {"$in": aliases}},
                {"provenance.metadata.visited_url": {"$in": aliases}},
                {"provenance.metadata.final_url": {"$in": aliases}},
                {"source.raw_metadata.original_link": {"$in": aliases}},
            ]}
            matches = list(records.find(query, {
                "source_url": 1, "source.created_at": 1, "content.text": 1,
                "handoff.status": 1, "handoff.reason": 1, "handoff.published_at": 1,
                "arena": 1,
            }))
            result = []
            for match in matches:
                text = (match.get("content") or {}).get("text") or ""
                result.append({"id": str(match["_id"]), "canonical_url": match["source_url"],
                               "text_chars": len(text.strip()), "arena": match.get("arena"),
                               "handoff": match.get("handoff"), "source_date":
                               (match.get("source") or {}).get("created_at")})
            status = ("missing" if not result else "multiple_matches" if len(result) > 1
                      else "present_nonempty" if result[0]["text_chars"] else "empty_text")
            counts[status] = counts.get(status, 0) + 1
            print(json.dumps({"target": row["url"], "status": status, "matches": result},
                             ensure_ascii=False, default=str))
        print(json.dumps({"targets": len(rows), "counts": counts}))
    return 0 if counts.get("present_nonempty") == len(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
