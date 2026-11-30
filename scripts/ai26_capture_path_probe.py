"""Prove the live localhost capture path with a synthetic X payload (issue #494).

The Firefox extension posts `{platform, api_url, platform_url, captured_at, body}` to
http://127.0.0.1:8765/capture. This sends exactly that envelope with the repository's synthetic X
timeline fixture, checks that the backend reports one accepted capture, and then removes the probe
record so the shared store keeps only real collected content.

Usage: PYTHONPATH=src:. python scripts/ai26_capture_path_probe.py [--keep]
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request

from laclaugpt_data_collection.config import Settings
from tests.fixtures import x_synthetic as xfx

PROBE_URL = "https://x.com/laclaugpt_probe/status/1500000000000000001"


def _post(payload: dict) -> tuple[int, str]:
    request = urllib.request.Request(
        "http://127.0.0.1:8765/capture",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.read().decode("utf-8", "replace")[:200]
    except urllib.error.HTTPError as exc:  # the backend answers with a status, not a traceback
        return exc.code, exc.read().decode("utf-8", "replace")[:200]


def _purge(settings) -> int:
    from pymongo import MongoClient

    client = MongoClient(settings.mongodb_uri, serverSelectionTimeoutMS=9000)
    try:
        collection = client[settings.mongodb_database][settings.effective_mongodb_collection]
        return collection.delete_many({"source_url": {"$regex": "laclaugpt_probe"}}).deleted_count
    finally:
        client.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep", action="store_true", help="leave the probe record in the store")
    args = parser.parse_args()

    body = json.loads(json.dumps(xfx.TIMELINE))
    payload = {
        "platform": "x",
        "api_url": "https://x.com/i/api/graphql/probe/UserTweets",
        "platform_url": PROBE_URL,
        "captured_at": "2026-11-30T06:10:00Z",
        "body": json.dumps(body),
    }
    status, text = _post(payload)
    print(f"POST /capture -> {status} {text}")
    if status != 200:
        return 1

    settings = Settings()
    from pymongo import MongoClient

    client = MongoClient(settings.mongodb_uri, serverSelectionTimeoutMS=9000)
    try:
        collection = client[settings.mongodb_database][settings.effective_mongodb_collection]
        found = list(collection.find({"source_url": {"$regex": "laclaugpt_probe"}}, {"source_url": 1, "handoff": 1, "provenance": 1}))
    finally:
        client.close()
    for document in found:
        provenance = (document.get("provenance") or [{}])[0]
        metadata = provenance.get("metadata") or {}
        print(
            "record:",
            document["source_url"],
            "| machine",
            metadata.get("machine"),
            "| execution",
            metadata.get("execution"),
            "| handoff",
            (document.get("handoff") or {}).get("status"),
            (document.get("handoff") or {}).get("reason"),
        )
    if not found:
        print("no record yet: the backend answers asynchronously; re-run in a moment")
        return 2
    if not args.keep:
        print("purged probe records:", _purge(settings))
    return 0


if __name__ == "__main__":
    sys.exit(main())
