"""Environment-first configuration with local-safe defaults.

All runtime state lives below ``data/``. The whole tree is gitignored and may
contain sensitive research material, credentials/config overlays, model caches,
logs, databases, downloaded files, and intermediate artifacts.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

from .distributed import ProjectNamespace

DATA_SUBDIRS = (
    "logs",
    "database",
    "config",
    "files",
    "csv",
    "jsonl",
    "codebooks",
    "sources",
    "downloads",
    "media",
    "models/ollama",
    "models/whisper",
    "cache",
    "tmp",
    "exports",
    "artifacts",
    "runs",
    "browser",
    "transcripts",
    "frames",
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="LACLAUGPT_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    project_id: str = "ai26"
    run_id: str = ""
    profile: str = "local"
    machine: Literal["laptop", "linux-server", "custom"] = "laptop"
    execution: Literal["cli", "cron", "systemd", "agent", "custom"] = "cli"
    browser: Literal["firefox-local", "worker", "none", "custom"] = "firefox-local"
    caller: str = "human-cli"
    private_config_dir: Path | None = None

    data_root: Path = Path("./data")
    sqlite_path: Path = Path("./data/database/collection.sqlite3")
    csv_path: Path = Path("./data/csv/records.csv")

    # auto is the preferred deployment contract: MongoDB is considered only when
    # explicitly configured; otherwise collection stays entirely local in CSV.
    # sqlite remains supported for backwards compatibility with existing deployments.
    record_backend: Literal["auto", "csv", "sqlite", "mongodb"] = "auto"
    object_backend: Literal["filesystem", "s3"] = "filesystem"
    cache_backend: Literal["memory", "redis"] = "memory"

    # Redis has three intentionally separate roles. AI26 currently opts into only
    # distributed configuration. Messaging and task coordination remain available
    # but disabled until there is an operational need for them.
    distributed_config_backend: Literal["local", "redis"] = "local"
    messaging_backend: Literal["none", "redis"] = "none"
    task_queue_backend: Literal["direct", "redis"] = "direct"
    redis_config_snapshot_root: Path = Path("./data/config/redis-snapshots")

    browser_host: str = "127.0.0.1"
    browser_port: int = 8765
    capture_media_inline: bool = False
    #: #568: download a detected TikTok video immediately instead of waiting for the cron runner.
    #: Requires ``capture_media_inline``; both stay off for normal AI26 text-only collection.
    capture_media_immediate: bool = False
    #: Allow the capture backend to listen beyond loopback (#503 follow-up). Off by default: the
    #: capture surface is meant to be reachable only from the machine that runs the browser. It is
    #: needed on a WSL2 laptop in NAT mode, where the Windows Firefox and the backend are on two
    #: different loopbacks; a listener on 0.0.0.0 is then forwarded to Windows' own localhost.
    browser_allow_bridge: bool = False
    capture_media_max_bytes: int = 64 * 1024 * 1024
    #: Explicitly re-authorize multimodal AI26 capture for the bounded TikTok pilot.
    #: The normal AI26 profile stays text-only; this flag is the single opt-in that
    #: turns on inline media and the Allas/Mongo pilot path (#568).
    ai26_tiktok_pilot: bool = False
    ai26_parliamentary_media: bool = False
    ai26_collection_id: str = "ai26_tiktok_multimodal_test"
    #: #178: keep verified video bytes on local disk for a localhost-only smoke test when the
    #: Allas project quota refuses writes (#396). Off by default and still requires
    #: ``ai26_tiktok_pilot``: it relaxes the media-plane guard, so it must be named explicitly and
    #: never inferred from the environment.
    ai26_tiktok_pilot_local_media: bool = False

    # Empty by default so auto mode never sends data to an unconfigured service.
    mongodb_uri: str = ""
    mongodb_database: str = "laclaugpt"
    mongodb_collection: str = ""
    mongodb_connect_timeout_ms: int = 2000
    mongodb_graph_max_depth: int = 3
    mongodb_source_contract: bool = False

    redis_url: str = ""
    redis_key_prefix: str = "laclaugpt"

    s3_endpoint: str = ""
    s3_endpoint_url: str = ""
    s3_region: str = ""
    s3_bucket: str = ""
    s3_prefix_root: str = "projects"
    s3_access_key: str = ""
    s3_access_key_id: str = ""
    s3_secret_key: str = ""
    s3_secret_access_key: str = ""
    # CSC Allas (the documented deployment target) rejects signature v4 uploads
    # with HTTP 411 and only accepts signature v2, so that is the default.
    # AWS S3 and providers that have retired SigV2 override this with s3v4.
    s3_signature_version: Literal["s3", "s3v4"] = "s3"
    # Path-style addressing against Allas fails uploads with a misleading
    # ``QuotaExceeded`` (HTTP 403) even when the bucket has free space. boto3's
    # ``auto`` resolves to virtual-host style for DNS-compatible bucket names,
    # which is what Allas requires, so ``path`` must stay opt-in.
    s3_addressing_style: Literal["auto", "virtual", "path"] = "auto"

    kg_enabled: bool = False
    kg_backend: Literal["none", "local", "mongodb", "arango"] = "none"
    kg_export_root: Path = Path("./data/exports/kg")
    arango_url: str = ""
    arango_database: str = "laclaugpt"

    ai26_hermes_enabled: bool = False

    rag_enabled: bool = False
    rag_backend: Literal["none", "neo4j", "queue", "custom"] = "none"
    rag_dataset: str = ""
    rag_failure_log: Path = Path("./data/logs/rag-index-failures.jsonl")
    neo4j_uri: str = ""
    neo4j_database: str = "neo4j"
    neo4j_user: str = ""
    neo4j_password: str = ""
    embedding_provider: Literal["none", "ollama", "remote", "custom"] = "none"
    embedding_endpoint: str = ""
    embedding_model: str = ""

    @property
    def effective_s3_endpoint(self) -> str:
        return self.s3_endpoint or self.s3_endpoint_url

    @property
    def effective_s3_access_key(self) -> str:
        return self.s3_access_key or self.s3_access_key_id

    @property
    def effective_s3_secret_key(self) -> str:
        return self.s3_secret_key or self.s3_secret_access_key

    @property
    def distributed_namespace(self) -> ProjectNamespace:
        return ProjectNamespace(
            project_id=self.project_id,
            redis_prefix=self.redis_key_prefix,
            mongo_database=self.mongodb_database,
            s3_prefix_root=self.s3_prefix_root,
        )

    @property
    def effective_mongodb_collection(self) -> str:
        return self.mongodb_collection or self.distributed_namespace.mongo_collection("records")

    @property
    def ai26_source_inventory_path(self) -> str:
        """The operational source inventory this deployment actually collects from.

        Discovery reads this file and nothing else, so an agent cannot point the study at a source
        list of its own choosing. The path is deployment configuration, not a task parameter.
        """
        return os.environ.get("LACLAUGPT_AI26_SOURCE_INVENTORY", "data/config/ai26.sources.toml")

    @property
    def ai26_media_enabled(self) -> bool:
        return self.ai26_tiktok_pilot or self.ai26_parliamentary_media

    def validate_parliamentary_media(self) -> None:
        if not self.ai26_parliamentary_media:
            return
        if (
            self.project_id != "ai26"
            or self.ai26_tiktok_pilot
            or self.ai26_collection_id != "ai26_parliamentary_multimodal"
            or not self.mongodb_uri
            or self.record_backend not in {"auto", "mongodb"}
            or self.object_backend != "s3"
            or not self.s3_bucket
            or not self.effective_s3_endpoint
        ):
            raise ValueError("AI26 parliamentary media requires its dedicated collection, MongoDB and S3")

    @property
    def ai26_text_only(self) -> bool:
        """AI26 object storage and media are disabled unless the TikTok pilot is explicit.

        The normal AI26 collection profile is text-only (#450).  #568 is a bounded
        multimodal exception; it must be opted into, never inferred from a stray S3
        setting left in an operator's environment.
        """
        return self.project_id.casefold() == "ai26" and not self.ai26_media_enabled

    @property
    def distributed_requested(self) -> bool:
        return (
            self.record_backend == "mongodb"
            or (self.record_backend == "auto" and bool(self.mongodb_uri))
            or (self.object_backend == "s3" and not self.ai26_text_only)
            or self.cache_backend == "redis"
            or self.distributed_config_backend == "redis"
            or self.messaging_backend == "redis"
            or self.task_queue_backend == "redis"
        )

    def data_path(self, *parts: str) -> Path:
        return self.data_root.joinpath(*parts)

    def ensure_local_directories(self) -> None:
        self.data_root.mkdir(parents=True, exist_ok=True)
        for relative in DATA_SUBDIRS:
            self.data_path(*relative.split("/")).mkdir(parents=True, exist_ok=True)
        if self.record_backend in {"sqlite", "auto", "csv"}:
            self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
            self.csv_path.parent.mkdir(parents=True, exist_ok=True)
        if self.kg_enabled and self.kg_backend == "local":
            self.kg_export_root.mkdir(parents=True, exist_ok=True)
        if self.rag_enabled:
            self.rag_failure_log.parent.mkdir(parents=True, exist_ok=True)
        if self.distributed_config_backend == "redis":
            self.redis_config_snapshot_root.mkdir(parents=True, exist_ok=True)

    def safe_summary(self) -> dict[str, str]:
        namespace = self.distributed_namespace
        return {
            "project_id": self.project_id,
            "run_id": self.run_id,
            "profile": self.profile,
            "machine": self.machine,
            "execution": self.execution,
            "browser": self.browser,
            "caller": self.caller,
            "record_backend": self.record_backend,
            "object_backend": "disabled" if self.ai26_text_only else self.object_backend,
            "cache_backend": self.cache_backend,
            "distributed_config_backend": self.distributed_config_backend,
            "messaging_backend": self.messaging_backend,
            "task_queue_backend": self.task_queue_backend,
            "data_root": str(self.data_root),
            "sqlite_path": str(self.sqlite_path),
            "csv_path": str(self.csv_path),
            "private_config_dir_configured": str(self.private_config_dir is not None),
            "redis_namespace": namespace.redis_base,
            "redis_config_snapshot_root": str(self.redis_config_snapshot_root),
            "mongodb_configured": str(bool(self.mongodb_uri)),
            "mongodb_database": self.mongodb_database,
            "mongodb_records_collection": self.effective_mongodb_collection,
            "s3_bucket": self.s3_bucket,
            "s3_project_prefix": namespace.s3_key("raw"),
            "s3_signature_version": self.s3_signature_version,
            "s3_addressing_style": self.s3_addressing_style,
            "browser_host": self.browser_host,
            "browser_port": str(self.browser_port),
            "capture_media_inline": str(self.capture_media_inline),
            "capture_media_immediate": str(self.capture_media_immediate),
            "capture_media_max_bytes": str(self.capture_media_max_bytes),
            "ai26_tiktok_pilot": str(self.ai26_tiktok_pilot),
            "ai26_collection_id": self.ai26_collection_id,
            "kg_enabled": str(self.kg_enabled),
            "kg_backend": self.kg_backend,
            "kg_export_root": str(self.kg_export_root),
            "rag_enabled": str(self.rag_enabled),
            "rag_backend": self.rag_backend,
            "rag_dataset": self.rag_dataset,
            "embedding_provider": self.embedding_provider,
            "embedding_model": self.embedding_model,
        }
