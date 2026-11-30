"""The optional Minet backend (issue #517), tested without the network and without Minet.

The rule the tests protect: Minet is an *optional* backend. Its absence must be a clear, single
failure in the Minet path and nothing at all anywhere else, and its output must be a canonical record
with the same provenance guarantees as every other collector.
"""

from __future__ import annotations

import csv
import hashlib
import io
import subprocess
from pathlib import Path

import pytest

from laclaugpt_data_collection.collectors import minet_backend
from laclaugpt_data_collection.collectors.minet_backend import (
    FetchedPage,
    MinetUnavailable,
    canonical_url,
    fetch_pages,
    minet_available,
    page_provenance,
)

REPORT_COLUMNS = (
    "url",
    "original_index",
    "resolved_url",
    "http_status",
    "datetime_utc",
    "fetch_error",
    "path",
    "mimetype",
    "encoding",
    "body_size",
    "body",
)


def _report(rows: list[dict[str, str]]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=REPORT_COLUMNS)
    writer.writeheader()
    for row in rows:
        writer.writerow({column: row.get(column, "") for column in REPORT_COLUMNS})
    return buffer.getvalue()


def _fake_run(report_text: str, *, returncode: int = 0, stderr: str = ""):
    """Stand in for `subprocess.run`, writing the report where the command asked for it."""

    def run(command, **kwargs):  # noqa: ANN001 - mirrors subprocess.run
        output = Path(command[command.index("-o") + 1])
        output.write_text(report_text, encoding="utf-8")
        return subprocess.CompletedProcess(command, returncode, stdout="", stderr=stderr)

    return run


def test_the_backend_is_detected_without_importing_minet(monkeypatch) -> None:
    monkeypatch.setattr(minet_backend.shutil, "which", lambda name: "/usr/bin/minet")
    assert minet_available() is True
    monkeypatch.setattr(minet_backend.shutil, "which", lambda name: None)
    assert minet_available() is False


def test_a_missing_backend_raises_one_clear_error(monkeypatch) -> None:
    monkeypatch.setattr(minet_backend.shutil, "which", lambda name: None)
    with pytest.raises(MinetUnavailable, match="web-mining"):
        fetch_pages(["https://example.invalid/a"])


def test_the_rest_of_the_package_imports_without_minet() -> None:
    # The collector modules the default pipeline uses must not depend on the optional backend.
    import laclaugpt_data_collection.collectors.rss as rss

    assert rss is not None


def test_fetch_parses_a_report_into_pages(monkeypatch) -> None:
    monkeypatch.setattr(minet_backend.shutil, "which", lambda name: "/usr/bin/minet")
    report = _report(
        [
            {
                "url": "https://example.invalid/a",
                "resolved_url": "https://example.invalid/a-final",
                "http_status": "200",
                "datetime_utc": "2026-11-30T10:00:00",
                "mimetype": "text/html",
                "body": "<html><title>A</title><body>text</body></html>",
            }
        ]
    )
    monkeypatch.setattr(minet_backend.subprocess, "run", _fake_run(report))

    pages = fetch_pages(["https://example.invalid/a"])

    assert len(pages) == 1
    page = pages[0]
    assert page.ok is True
    assert page.resolved_url == "https://example.invalid/a-final"
    assert "text" in page.body
    assert page.failure_reason == ""


def test_duplicate_seeds_are_fetched_once(monkeypatch) -> None:
    monkeypatch.setattr(minet_backend.shutil, "which", lambda name: "/usr/bin/minet")
    captured: dict[str, str] = {}

    def run(command, **kwargs):  # noqa: ANN001
        seeds = Path(command[command.index("-i") + 1]).read_text(encoding="utf-8")
        captured["seeds"] = seeds
        output = Path(command[command.index("-o") + 1])
        output.write_text(
            _report(
                [
                    {
                        "url": "https://example.invalid/a",
                        "http_status": "200",
                        "body": "<html>x</html>",
                    }
                ]
            ),
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(minet_backend.subprocess, "run", run)
    pages = fetch_pages(
        [
            "https://example.invalid/a",
            "https://example.invalid/a/",
            "https://example.invalid/a#section",
        ]
    )

    assert [page.url for page in pages] == ["https://example.invalid/a"]
    # One row in the seed file, because a URL that appears three times is one target.
    assert captured["seeds"].strip().splitlines() == ["url", "https://example.invalid/a"]


def test_an_http_error_is_reported_not_silently_dropped(monkeypatch) -> None:
    monkeypatch.setattr(minet_backend.shutil, "which", lambda name: "/usr/bin/minet")
    report = _report([{"url": "https://example.invalid/gone", "http_status": "403", "body": ""}])
    monkeypatch.setattr(minet_backend.subprocess, "run", _fake_run(report))

    page = fetch_pages(["https://example.invalid/gone"])[0]

    assert page.ok is False
    assert page.failure_reason == "http_403"


def test_a_url_missing_from_the_report_is_a_backend_failure(monkeypatch) -> None:
    monkeypatch.setattr(minet_backend.shutil, "which", lambda name: "/usr/bin/minet")
    monkeypatch.setattr(minet_backend.subprocess, "run", _fake_run(_report([])))

    page = fetch_pages(["https://example.invalid/never"])[0]

    assert page.ok is False
    assert "no row" in page.failure_reason


def test_a_failed_minet_invocation_surfaces_its_stderr(monkeypatch) -> None:
    monkeypatch.setattr(minet_backend.shutil, "which", lambda name: "/usr/bin/minet")
    monkeypatch.setattr(
        minet_backend.subprocess, "run", _fake_run("", returncode=2, stderr="bad flag")
    )
    with pytest.raises(RuntimeError, match="bad flag"):
        fetch_pages(["https://example.invalid/a"])


def test_unicode_survives_the_round_trip(monkeypatch) -> None:
    monkeypatch.setattr(minet_backend.shutil, "which", lambda name: "/usr/bin/minet")
    body = "<html><body>Ääkköset, 日本語, Ελληνικά — discourse</body></html>"
    report = _report([{"url": "https://example.invalid/u", "http_status": "200", "body": body}])
    monkeypatch.setattr(minet_backend.subprocess, "run", _fake_run(report))

    page = fetch_pages(["https://example.invalid/u"])[0]

    assert page.body == body
    assert "日本語" in page.body


def test_provenance_names_the_backend_its_version_and_the_seed() -> None:
    page = FetchedPage(
        url="https://example.invalid/a",
        resolved_url="https://example.invalid/a",
        http_status="200",
        mimetype="text/html",
        body="<html>body</html>",
        fetched_at="2026-11-30T10:00:00",
    )
    provenance = page_provenance(
        page, seed="issue-517 demo", version="minet 4.2.1", extracted_chars=42
    )

    assert provenance["backend"] == "minet"
    assert provenance["backend_version"] == "minet 4.2.1"
    assert provenance["seed"] == "issue-517 demo"
    assert provenance["text_only"] is True
    assert provenance["body_sha256"] == hashlib.sha256(b"<html>body</html>").hexdigest()
    assert provenance["failure"] == ""


def test_canonical_urls_collapse_duplicates() -> None:
    assert canonical_url("https://example.invalid/a#x") == "https://example.invalid/a"
    assert canonical_url(" https://example.invalid/a/ ") == "https://example.invalid/a"
    assert canonical_url("") == ""


def test_the_command_is_text_only(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(minet_backend.shutil, "which", lambda name: "/usr/bin/minet")
    commands: list[list[str]] = []

    def run(command, **kwargs):  # noqa: ANN001
        commands.append(list(command))
        output = Path(command[command.index("-o") + 1])
        output.write_text(
            _report([{"url": "https://example.invalid/a", "http_status": "200", "body": "x"}])
        )
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(minet_backend.subprocess, "run", run)
    fetch_pages(["https://example.invalid/a"], threads=2, timeout=15, workdir=tmp_path)

    command = commands[0]
    # Contents come back in the report (no file folder to keep), HTML only, no PDF or media switch.
    assert "-c" in command
    assert "--only-html" in command
    assert "-t" in command and command[command.index("-t") + 1] == "2"
    assert command[command.index("--timeout") + 1] == "15"
    assert "screenshot" not in command
