"""Build the private AI26 parliamentary browser roster from reviewed inventory."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from pathlib import Path

import yaml

PLATFORMS = {
    "x": "https://x.com/{handle}",
    "instagram": "https://www.instagram.com/{handle}/",
    "tiktok": "https://www.tiktok.com/@{handle}",
}
VERIFIED = {"official_link", "owner_supplied"}


def build_config(base: dict, inventory: dict) -> dict:
    if (
        base.get("study") != "ai26"
        or inventory.get("study") != "ai26"
        or inventory.get("arena") != "parliamentary"
    ):
        raise ValueError("AI26 parliamentary inputs required")
    groups = {}
    seen = {}
    for row in inventory["accounts"]:
        if row.get("verification") not in VERIFIED:
            continue
        actor, party, platform = (row[k] for k in ("actor", "party", "platform"))
        handle = row["handle"].removeprefix("@")
        if platform not in PLATFORMS or not re.fullmatch(r"[A-Za-z0-9_.]+", handle):
            raise ValueError(f"Invalid account for {platform}")
        key = (actor, party)
        route = (platform, handle.casefold())
        if route in seen and seen[route] != key:
            raise ValueError(f"Conflicting attribution for {platform}/{handle}")
        if route in seen:
            continue
        seen[route] = key
        gid = (
            "parliamentary-"
            + hashlib.sha256(json.dumps(key, ensure_ascii=False).encode()).hexdigest()[
                :16
            ]
        )
        group = groups.setdefault(
            key, {"id": gid, "name": actor, "arena": "parliamentary", "accounts": {}}
        )
        group["accounts"].setdefault(platform, []).append(handle)
    if not groups:
        raise ValueError("No reviewed accounts in inventory")
    # Dedicated browser configuration, not a replacement for the global source manifest.
    return {
        **base,
        "groups": list(groups.values()),
        "parties": [],
        "candidates": [],
        "expected_candidates": 0,
        "discovery_queries": [],
        "platforms": {
            p: {"enabled": True, "base_urls": [url]} for p, url in PLATFORMS.items()
        },
        "collection_policy": {
            **base.get("collection_policy", {}),
            "drop_unattributed_x": True,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--discovery-inventory", type=Path, help="opt-in text-only topic discovery")
    args = parser.parse_args()
    result = build_config(
        yaml.safe_load(args.base.read_text()), json.loads(args.inventory.read_text())
    )
    if args.discovery_inventory:
        discovery = json.loads(args.discovery_inventory.read_text())
        if discovery.get("study") != "ai26":
            raise ValueError("AI26 discovery inventory required")
        terms = discovery["discovery"]["terms"]
        queries = []
        # Rotate a bounded sample on the host as needed; no private-person searches.
        for region, selected in (("FI", terms["FI"] + terms["SV"]), ("GLOBAL_AI", terms["GLOBAL_AI"])):
            for term in selected:
                queries.append({"platform": "x", "query": term, "region": region})
                queries.append({"platform": "tiktok", "query": term, "region": region})
        # Instagram only supports single hashtags; use a small bounded subset.
        queries.extend({"platform": "instagram", "query": term, "region": "FI"}
                       for term in terms["FI"][:6] if term.isalnum())
        result["discovery_queries"] = queries[:60]
        result["collection_policy"]["drop_unattributed_x"] = False
        result["collection_policy"]["fetch_external_links_as_web_sources"] = False
    # Exclusive creation; never replace the operational config or write world-readable targets.
    fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        yaml.safe_dump(result, out, sort_keys=False, allow_unicode=True)
    print(f"Prepared {len(result['groups'])} actor groups (private output)")


if __name__ == "__main__":
    main()
