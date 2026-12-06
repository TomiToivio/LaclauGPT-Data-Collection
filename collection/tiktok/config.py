"""One readable TOML file per collector, and no layered configuration (#581).

Everything a researcher needs to change is in ``tiktok.toml``; everything secret stays in the
ignored environment file. There is no plugin registry, no per-environment merge, no Redis-backed
configuration document — the file is the configuration, and reading it tells you what a run will do.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_CONFIG = Path(__file__).with_name("tiktok.toml")


class ConfigError(ValueError):
    """The settings file cannot be used as written."""


@dataclass(frozen=True)
class Settings:
    dataset: str
    enabled: bool
    max_videos: int
    accounts: tuple[str, ...]
    searches: tuple[str, ...]
    hashtags: tuple[str, ...]
    download: bool
    upload_to_allas: bool
    parallel_downloads: int
    database: str
    collection: str
    analysis_collection: str
    project: str
    reason: str
    staging_dir: Path
    extra: dict[str, Any] = field(default_factory=dict)


def load(path: str | Path = DEFAULT_CONFIG) -> Settings:
    file = Path(path)
    if not file.is_file():
        raise ConfigError(f"settings file not found: {file}")
    with file.open("rb") as handle:
        raw = tomllib.load(handle)

    collection = raw.get("collection") or {}
    tiktok = raw.get("tiktok") or {}
    media = raw.get("media") or {}
    database = raw.get("database") or {}

    accounts = tuple(str(name).lstrip("@") for name in (tiktok.get("accounts") or []))
    if not accounts and not (tiktok.get("searches") or tiktok.get("hashtags")):
        raise ConfigError("at least one account, search or hashtag is required")
    if not database.get("name") or not database.get("collection"):
        raise ConfigError("[database] name and collection are required")

    max_videos = int(collection.get("max_videos", 50))
    if not 1 <= max_videos <= 500:
        raise ConfigError("max_videos must be between 1 and 500; the pilot is bounded on purpose")

    return Settings(
        dataset=str(collection.get("dataset") or "ai26_tiktok_test"),
        enabled=bool(collection.get("enabled", True)),
        max_videos=max_videos,
        accounts=accounts,
        searches=tuple(str(term) for term in (tiktok.get("searches") or [])),
        hashtags=tuple(str(tag).lstrip("#") for tag in (tiktok.get("hashtags") or [])),
        download=bool(media.get("download", True)),
        upload_to_allas=bool(media.get("upload_to_allas", True)),
        parallel_downloads=max(1, int(media.get("parallel_downloads", 3))),
        database=str(database["name"]),
        collection=str(database["collection"]),
        # A collection in the same database, not a second database: #581 says one database with three
        # collections, and a least-privilege user with readWrite on `laclaugpt` cannot create anything in
        # another database — the handoff would fail at its first index.
        analysis_collection=str(database.get("analysis_collection") or "laclaugpt_data_analysis"),
        project=str(collection.get("project") or "AI26"),
        reason=str(
            collection.get("reason")
            or "AI26 multimodal pilot: public TikTok content on AI and work"
        ),
        staging_dir=Path(media.get("staging_dir") or "data/tiktok-staging"),
        extra={
            key: value
            for key, value in raw.items()
            if key not in {"collection", "tiktok", "media", "database"}
        },
    )
