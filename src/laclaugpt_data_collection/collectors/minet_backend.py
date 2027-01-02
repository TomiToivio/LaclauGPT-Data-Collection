"""Minet as an optional, text-only fetch backend (issue #517).

Minet has been a declared dependency since the `web-mining` extra existed, which is not the same as
being usable. This module makes one narrow capability operational — *fetch these public pages, give
me their text* — and nothing else. It is deliberately not a second all-platform scraper:

* it uses `minet fetch`, the documented CLI surface, and nothing that needs a login or a cookie jar;
* it fetches HTML pages only (`--only-html`) and never downloads PDFs, images, audio or video, which
  keeps AI26 text-first and keeps object storage out of the path entirely;
* it is opt-in, lazily imported and feature-detected: when the executable is absent the collector
  raises one clear error and the rest of the repository is untouched.

`minet` is invoked as a subprocess rather than imported, because the CLI is the interface Minet
documents and versions, and because a heavy optional dependency must not be importable state that
the core collector depends on.
"""

from __future__ import annotations

import csv
import hashlib
import json
import shutil
import subprocess
import tempfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urldefrag, urlparse

BACKEND_NAME = "minet"
USER_AGENT = "LaclauGPT-AI26-minet/1.0 (+research; contact: tomi.toivio@helsinki.fi)"

#: Minet writes whole HTML documents into the report; Python's csv module refuses fields above
#: 128 kB by default, which every real article exceeds.
CSV_FIELD_LIMIT = 32 * 1024 * 1024


class MinetUnavailable(RuntimeError):
    """The optional backend is not installed. The caller must be able to carry on without it."""


@dataclass(frozen=True, slots=True)
class FetchedPage:
    """One fetched page, with everything a canonical record needs to cite it."""

    url: str
    resolved_url: str
    http_status: str
    mimetype: str
    body: str
    fetched_at: str
    fetch_error: str = ""

    @property
    def ok(self) -> bool:
        return not self.fetch_error and self.http_status.startswith("2") and bool(self.body.strip())

    @property
    def failure_reason(self) -> str:
        if self.fetch_error:
            return f"fetch_error: {self.fetch_error}"
        if not self.http_status.startswith("2"):
            return f"http_{self.http_status or 'unknown'}"
        if not self.body.strip():
            return "empty_body"
        return ""


def minet_executable() -> str | None:
    """Feature detection without importing anything: is the CLI on PATH?"""
    return shutil.which("minet")


def minet_available() -> bool:
    return minet_executable() is not None


def minet_version(executable: str | None = None) -> str:
    """The backend's own version string, recorded on every record it produces."""
    binary = executable or minet_executable()
    if not binary:
        raise MinetUnavailable(
            "minet is not installed; install the optional extra with `pip install -e '.[web-mining]'`"
            " — the default collectors do not need it"
        )
    try:
        completed = subprocess.run(
            [binary, "--version"], capture_output=True, text=True, timeout=60, check=False
        )
    except OSError as exc:  # pragma: no cover - defensive
        raise MinetUnavailable(f"minet could not be executed: {exc}") from exc
    return (
        (completed.stdout or completed.stderr).strip().splitlines()[-1]
        if completed.returncode == 0
        else ""
    )


def canonical_url(url: str) -> str:
    """Defragment and trim: two links to the same page are one target."""
    return urldefrag(url.strip())[0].rstrip("/") if url.strip() else ""


def fetch_pages(
    urls: Iterable[str],
    *,
    threads: int = 4,
    timeout: int = 30,
    retries: int = 1,
    max_redirects: int = 5,
    throttle: float = 0.0,
    workdir: Path | None = None,
) -> list[FetchedPage]:
    """Fetch public HTML pages through `minet fetch`, one row per unique URL.

    Duplicates in the seed list collapse before the fetch, so a URL that appears twice in a manifest
    is fetched once and cannot produce two records.
    """
    binary = minet_executable()
    if not binary:
        raise MinetUnavailable(
            "minet is not installed: the Minet backend is unavailable. Install the optional extra "
            "with `pip install -e '.[web-mining]'`; the default collectors do not need it."
        )

    unique: list[str] = []
    seen: set[str] = set()
    for url in urls:
        target = canonical_url(str(url))
        if target and target not in seen:
            seen.add(target)
            unique.append(target)
    if not unique:
        return []

    with tempfile.TemporaryDirectory(dir=str(workdir) if workdir else None) as tmp:
        tmpdir = Path(tmp)
        seeds = tmpdir / "seeds.csv"
        report = tmpdir / "report.csv"
        seeds.write_text(
            "url\n" + "".join(json.dumps(url)[1:-1] + "\n" for url in unique), encoding="utf-8"
        )
        command = [
            binary,
            "fetch",
            "url",
            "-i",
            str(seeds),
            "-c",  # contents in the report: no file folder, no object storage
            "--only-html",
            "--standardize-encoding",
            "--silent",
            "-t",
            str(threads),
            "--timeout",
            str(timeout),
            "--retries",
            str(retries),
            "--max-redirects",
            str(max_redirects),
            "-o",
            str(report),
            "-H",
            f"User-Agent: {USER_AGENT}",
        ]
        if throttle:
            command += ["--throttle", str(throttle)]
        completed = subprocess.run(command, capture_output=True, text=True, timeout=timeout * 12)
        if completed.returncode != 0 or not report.exists():
            detail = (completed.stderr or completed.stdout or "").strip()[:400]
            raise RuntimeError(f"minet fetch failed ({completed.returncode}): {detail}")
        return _read_report(report, unique)


def _read_report(report: Path, unique: Sequence[str]) -> list[FetchedPage]:
    csv.field_size_limit(CSV_FIELD_LIMIT)
    pages: dict[str, FetchedPage] = {}
    with report.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            url = canonical_url(row.get("url", ""))
            if not url:
                continue
            pages[url] = FetchedPage(
                url=url,
                resolved_url=row.get("resolved_url", "") or url,
                http_status=str(row.get("http_status", "") or ""),
                mimetype=row.get("mimetype", "") or "",
                body=row.get("body", "") or "",
                fetched_at=row.get("datetime_utc", "") or "",
                fetch_error=row.get("fetch_error", "") or "",
            )
    # A URL minet never reported on is a failure of this backend, not of the site: say so instead of
    # silently dropping the target.
    missing = [
        FetchedPage(
            url=url,
            resolved_url=url,
            http_status="",
            mimetype="",
            body="",
            fetched_at="",
            fetch_error="no row in the minet report",
        )
        for url in unique
        if url not in pages
    ]
    return [pages[url] for url in unique if url in pages] + missing


def page_provenance(
    page: FetchedPage,
    *,
    seed: str = "",
    query: str = "",
    version: str = "",
    extracted_chars: int = 0,
) -> dict[str, Any]:
    """The record's account of where its text came from, including the backend's version."""
    return {
        "backend": BACKEND_NAME,
        "backend_version": version,
        "backend_command": "minet fetch --only-html",
        "seed": seed,
        "query": query,
        "visited_url": page.url,
        "resolved_url": page.resolved_url,
        "http_status": page.http_status,
        "mimetype": page.mimetype,
        "fetched_at": page.fetched_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "body_sha256": hashlib.sha256(page.body.encode("utf-8", "replace")).hexdigest(),
        "body_bytes": len(page.body.encode("utf-8", "replace")),
        "extracted_chars": extracted_chars,
        "failure": page.failure_reason,
        "text_only": True,
    }


def host_of(url: str) -> str:
    return urlparse(url).netloc.casefold()
