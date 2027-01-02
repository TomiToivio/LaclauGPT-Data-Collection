"""Verify the TikTok pilot targets against the live pages, and enforce the pilot caps (#568).

The issue asks for a small test sample, not a corpus: every surface is capped, and every account is supposed to be
verified before it is registered. This tool does the verification half — it fetches each target the way a
researcher's browser would, runs the *existing* TikTok parser over what the page embeds, and reports what was
actually there.

Read-only by design. It writes no records and downloads no media: the pilot's capture → download → upload path is
exercised by the Firefox extension and the loopback server, and a verifier that also wrote to the shared store
would make "did the pilot capture this?" unanswerable.

Two honest outcomes matter as much as success:

* a page whose embedded data yields no items is reported `no_items` — that is what a login-walled or
  region-blocked surface looks like from outside, and it must not be counted as "verified";
* a surface that returns items but nothing about AI is reported with what it did return, so a candidate handle is
  judged on its content rather than on being listed somewhere.

Caps are applied per surface and in total, in the order the surfaces are configured, so a rerun of the same
registry yields the same bounded sample.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from collections.abc import Iterable, Mapping, Sequence

import httpx

from laclaugpt_data_collection.collectors.platforms.tiktok import capture

REPO = Path(__file__).resolve().parents[1]
DEFAULT_REGISTRY = REPO / "configs" / "ai26_tiktok_pilot_targets.toml"

#: A browser's user agent. The pages are the same pages a researcher sees; the parser reads what they embed.
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"

#: Video-only pilot: these item shapes are excluded and counted rather than captured.
EXCLUSION_LIVE = "livestream"
EXCLUSION_IMAGE_POST = "image_post"


@dataclass(slots=True)
class TargetResult:
    """What one configured surface actually returned."""

    label: str
    kind: str
    url: str
    required: bool
    language: str
    provenance: str
    status: str
    http_status: int = 0
    items_seen: int = 0
    unique_videos: int = 0
    excluded_live: int = 0
    excluded_image: int = 0
    handles: list[str] = field(default_factory=list)
    sample_video_ids: list[str] = field(default_factory=list)
    #: What the page said about the account itself, which is verifiable even when the video list is fetched
    #: client-side: handle, follower count, the account's own video count.
    account: dict[str, Any] = field(default_factory=dict)
    #: Which embedded scopes the page carried, so "no items" can be told apart from "a different page shape".
    scopes: list[str] = field(default_factory=list)


def target_url(entry: Mapping[str, Any]) -> str:
    """The URL a target stands for, whether it is given directly or as a handle."""
    url = str(entry.get("url") or "").strip()
    if url:
        return url
    handle = str(entry.get("handle") or "").strip().lstrip("@")
    return f"https://www.tiktok.com/@{handle}" if handle else ""


def label_of(entry: Mapping[str, Any]) -> str:
    return str(entry.get("label") or entry.get("handle") or entry.get("url") or "").strip()


def load_registry(path: str | Path) -> dict[str, Any]:
    payload = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    if not payload.get("targets"):
        raise SystemExit(f"no [[targets]] in {path}")
    return payload


def embedded_scopes(html: str) -> dict[str, Any]:
    """The page's embedded scope object, or an empty one.

    Read here rather than through the collector because the verifier needs the *account* metadata, which no post
    parser returns: a public profile without a server-rendered video list is still a verifiable profile.
    """
    match = re.search(
        r'<script[^>]+id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>', html, re.S
    )
    if not match:
        return {}
    try:
        payload = json.loads(match.group(1))
    except (ValueError, TypeError):
        return {}
    scope = payload.get("__DEFAULT_SCOPE__") or payload.get("__DEFAULT_SCOPE") or {}
    return scope if isinstance(scope, Mapping) else {}


def account_summary(scope: Mapping[str, Any]) -> dict[str, Any]:
    """Handle, followers and video count as the page states them — no inference, no guesses."""
    detail = scope.get("webapp.user-detail")
    if not isinstance(detail, Mapping):
        return {}
    info = detail.get("userInfo") if isinstance(detail.get("userInfo"), Mapping) else {}
    user = info.get("user") if isinstance(info.get("user"), Mapping) else {}
    stats = info.get("stats") if isinstance(info.get("stats"), Mapping) else {}
    if not user:
        return {}
    return {
        "handle": str(user.get("uniqueId") or ""),
        "verified": bool(user.get("verified")),
        "private": bool(user.get("privateAccount")),
        "followers": int(stats.get("followerCount") or 0),
        "videos": int(stats.get("videoCount") or 0),
        "status_code": detail.get("statusCode"),
    }


def is_live(item: Mapping[str, Any]) -> bool:
    """A livestream is not a video post: no downloadable file, and no analysis sample."""
    if item.get("liveRoomInfo") or item.get("roomId"):
        return True
    return str(item.get("awemeType") or "") == "88"  # TikTok's live aweme type


def is_image_post(item: Mapping[str, Any]) -> bool:
    """An image carousel is excluded from a video pilot and reported, not captured as a broken video."""
    if item.get("imagePostInfo") or item.get("imagePost"):
        return True
    images = item.get("imagePostInfo") or {}
    return bool(isinstance(images, Mapping) and images.get("images"))


def split_items(items: Iterable[Mapping[str, Any]]) -> tuple[list[dict], int, int]:
    """The eligible video items, plus how many livestreams and image posts were excluded."""
    videos: list[dict] = []
    live = image = 0
    for item in items:
        if is_live(item):
            live += 1
            continue
        if is_image_post(item):
            image += 1
            continue
        videos.append(dict(item))
    return videos, live, image


def verify_target(entry: Mapping[str, Any], *, client: httpx.Client) -> TargetResult:
    """Fetch one target and report what the parser found, without pretending a wall is a result."""
    url = target_url(entry)
    result = TargetResult(
        label=label_of(entry),
        kind=str(entry.get("kind") or "profile"),
        url=url,
        required=bool(entry.get("required")),
        language=str(entry.get("language") or ""),
        provenance=str(entry.get("provenance") or ""),
        status="unreachable",
    )
    if not url:
        result.status = "no_url"
        return result
    try:
        response = client.get(url)
    except httpx.HTTPError:
        return result
    result.http_status = response.status_code
    if response.status_code >= 400:
        result.status = "blocked"
        return result

    items = capture(response.text, "https://www.tiktok.com", url)
    result.items_seen = len(items)
    videos, live, image = split_items(items)
    result.excluded_live = live
    result.excluded_image = image
    unique: dict[str, dict] = {}
    for item in videos:
        video_id = str(item.get("id") or item.get("aweme_id") or "").strip()
        if video_id and video_id not in unique:
            unique[video_id] = item
    result.unique_videos = len(unique)
    result.sample_video_ids = list(unique)[:5]
    scope = embedded_scopes(response.text)
    result.scopes = sorted(scope)
    result.account = account_summary(scope)
    result.handles = sorted(
        {
            str((item.get("author") or {}).get("uniqueId") or "").strip()
            for item in unique.values()
            if isinstance(item.get("author"), Mapping)
        }
        - {""}
    )
    if unique:
        result.status = "ok"
    elif result.account:
        # The profile is public and states its own handle and counts; the video list arrives over XHR and is
        # captured by the extension, not by a plain GET. Calling this "no items" would read as an empty account.
        result.status = "account_public_items_client_side"
    elif scope:
        result.status = "client_side_only"
    else:
        result.status = "no_items"
    return result


def apply_caps(
    results: Sequence[TargetResult], *, per_surface_cap: int, total_cap: int
) -> tuple[list[TargetResult], dict[str, int]]:
    """Bound the sample the way the pilot says: per surface, then in total, in configured order.

    The caps are applied to the *counts*, not to a stored list, because this tool does not keep the items. What
    it reports is how many of each surface would be kept and which surfaces lose the rest — the number a
    researcher needs to know whether a "small sample" is still small.
    """
    kept: list[TargetResult] = []
    remaining = max(total_cap, 0)
    summary = {
        "per_surface_cap": per_surface_cap,
        "total_cap": total_cap,
        "kept_total": 0,
        "trimmed": 0,
    }
    for result in results:
        allowance = min(max(per_surface_cap, 0), remaining)
        kept_count = min(result.unique_videos, allowance)
        trimmed = result.unique_videos - kept_count
        summary["trimmed"] += trimmed
        summary["kept_total"] += kept_count
        remaining -= kept_count
        capped = TargetResult(**{**asdict(result), "unique_videos": kept_count})
        capped.sample_video_ids = result.sample_video_ids[:kept_count]
        kept.append(capped)
    return kept, summary


def fetch_and_verify(
    registry: Mapping[str, Any], *, timeout: float = 30.0
) -> tuple[list[TargetResult], dict[str, int]]:
    pilot = registry.get("pilot") or {}
    per_surface_cap = int(pilot.get("per_surface_cap") or 10)
    total_cap = int(pilot.get("total_cap") or 50)
    with httpx.Client(
        timeout=timeout,
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT, "Accept-Language": "fi-FI,fi;q=0.9,en;q=0.8"},
    ) as client:
        results = [verify_target(entry, client=client) for entry in registry["targets"]]
    return apply_caps(results, per_surface_cap=per_surface_cap, total_cap=total_cap)


def render_markdown(
    results: Sequence[TargetResult], summary: Mapping[str, int], registry: Mapping[str, Any]
) -> str:
    pilot = registry.get("pilot") or {}
    lines = [
        f"Pilot `{pilot.get('name', '')}` — per-surface cap {summary['per_surface_cap']}, "
        f"total cap {summary['total_cap']}, kept {summary['kept_total']}, trimmed {summary['trimmed']}.",
        "",
        "| target | kind | required | HTTP | videos | unique | kept | excluded (live/image) | account | status |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for result in results:
        account = result.account
        handles = (
            f"@{account['handle']} · {account['followers']} followers · {account['videos']} videos"
            if account
            else "—"
        )
        lines.append(
            f"| {result.label} | {result.kind} | {'yes' if result.required else 'no'} | {result.http_status or '—'} | "
            f"{result.items_seen} | {result.unique_videos} | {result.unique_videos} | "
            f"{result.excluded_live} / {result.excluded_image} | {handles} | {result.status} |"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--timeout", type=float, default=30.0)
    args = parser.parse_args(argv)

    registry = load_registry(args.registry)
    results, summary = fetch_and_verify(registry, timeout=args.timeout)
    if args.json:
        print(
            json.dumps(
                {
                    "pilot": registry.get("pilot"),
                    "summary": summary,
                    "targets": [asdict(r) for r in results],
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    print(render_markdown(results, summary, registry))
    missing = [r.label for r in results if r.required and r.status != "ok"]
    if missing:
        print("\nrequired targets not verified: " + ", ".join(missing), file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
