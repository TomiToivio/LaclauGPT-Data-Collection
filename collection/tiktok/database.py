"""Only durable MongoDB writes and idempotent transfer."""
from typing import Any

from schema import now, validate

COLLECTION = "laclaugpt_data_collection"
ANALYSIS = "laclaugpt_data_analysis"


def setup(db: Any) -> None:
    for name in (COLLECTION, ANALYSIS):
        db[name].create_index("source_url", unique=True)
    db[COLLECTION].create_index([("source_downloaded", 1), ("source_processing", 1)])


def save(db: Any, record: dict) -> bool:
    validate(record)
    url = record["source_url"]
    result = db[COLLECTION].update_one(
        {"source_url": url}, {"$setOnInsert": record}, upsert=True)
    if result.upserted_id is not None:
        return True
    db[COLLECTION].update_one({"source_url": url}, {
        "$addToSet": {"source_project": {"$each": record["source_project"]}},
        "$set": {"source_update": now()},
    })
    # Refresh the operational media URL only while awaiting archival.
    if record["source_file"]:
        db[COLLECTION].update_one({"source_url": url, "source_downloaded": False},
                                  {"$set": {"source_file": record["source_file"]}})
    return False


def handoff(db: Any, limit: int = 50) -> int:
    count = 0
    for row in db[COLLECTION].find({"source_downloaded": True,
                                    "source_processing": False}).limit(limit):
        row.pop("_id")
        validate(row)
        url = row["source_url"]
        # Never pass a signed URL to downstream consumers.
        if row["source_file"]:
            row["source_file"] = row["source_file"].split("?")[0]
        row["source_processing"] = True
        db[ANALYSIS].update_one({"source_url": url}, {"$setOnInsert": row}, upsert=True)
        db[COLLECTION].update_one({"source_url": url}, {"$set": {
            "source_processing": True, "source_update": now()}})
        count += 1
    return count
