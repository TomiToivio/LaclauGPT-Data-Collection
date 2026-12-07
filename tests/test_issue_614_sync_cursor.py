"""The local→shared sync must make progress and must respect a study's refusals (#614).

Two defects were measured on NooPunk before this test existed:

* `fi27-browser-sync` ran every 15 minutes and reported `scanned: 100, synced: 100`
  each time — the same first 100 records, because the run always started at byte 0
  and the Redis dedup key carried the run id. Everything captured after those 100
  never reached the shared store.
* The 100 mis-attributed OpenAI records that were deleted from `fi27__records` came
  back on the next run, because the copy in the local capture output still counted
  as eligible. A deletion that a timer undoes is not a cleanup.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from laclaugpt_data_collection import distributed_sync
from laclaugpt_data_collection.distributed_sync import sync_normalized_records

STUDY = "study: fi27\nwindow: {{start: 2026-01-01, end: 2030-12-31}}\nplatforms:\n  x: {{enabled: true}}\ncollection_policy:\n  drop_unattributed_x: {flag}\n"


class _Sink:
    """Stands in for DistributedCaptureSink: records what would cross into the store."""

    def __init__(self, settings) -> None:
        self.ingested: list[str] = []
        self.redis = None
        _Sink.last = self

    def assert_private_config(self, path) -> None:  # noqa: D401 - signature mirror
        return None

    def ingest(self, record) -> None:
        self.ingested.append(str(record["source_url"]))


@pytest.fixture()
def env(tmp_path, monkeypatch):
    data_root = tmp_path / "root"
    (data_root / "normalized").mkdir(parents=True)
    monkeypatch.setattr(distributed_sync, "DistributedCaptureSink", _Sink)
    settings = SimpleNamespace(project_id="fi27", run_id="run-1")
    return data_root, settings


def _study(tmp_path: Path, *, drop: bool) -> str:
    path = tmp_path / "study.yaml"
    path.write_text(STUDY.format(flag="true" if drop else "false"), encoding="utf-8")
    return str(path)


def _record(url: str, *, text: str = "synthetic body", unattributed: bool = False) -> dict:
    metadata = {"unattributed": True} if unattributed else {}
    return {
        "source_url": url,
        "collection_id": "fi27",
        "source": {"platform": "x", "author": "synth_actor", "raw_metadata": metadata},
        "content": {"text": text},
    }


def _write(data_root: Path, records: list[dict], name: str = "x.jsonl") -> None:
    body = "".join(json.dumps(r) + "\n" for r in records)
    (data_root / "normalized" / name).write_text(body, encoding="utf-8")


def _run(data_root, settings, study, limit=25):
    return sync_normalized_records(
        settings, study_config=study, data_root=data_root, limit=limit
    )


def test_a_second_run_reaches_records_the_first_run_left_behind(env, tmp_path) -> None:
    data_root, settings = env
    study = _study(tmp_path, drop=False)
    _write(data_root, [_record(f"https://x.com/synth/{i}") for i in range(3)])

    first = _run(data_root, settings, study, limit=2)
    assert first["synced"] == 2

    second = _run(data_root, settings, study, limit=2)
    assert second["synced"] == 1, "the cursor must continue past the first run, not rescan"
    assert second["refused"] == 0
    assert _Sink.last.ingested[-1] == "https://x.com/synth/2"


def test_the_cursor_is_persisted_between_runs(env, tmp_path) -> None:
    data_root, settings = env
    study = _study(tmp_path, drop=False)
    _write(data_root, [_record("https://x.com/synth/0")])

    _run(data_root, settings, study)
    cursor = json.loads((data_root / "state" / distributed_sync.CURSOR_FILE).read_text())
    assert cursor["files"]["x.jsonl"]["offset"] > 0


def test_a_refused_record_never_crosses_into_the_store(env, tmp_path) -> None:
    data_root, settings = env
    study = _study(tmp_path, drop=True)
    _write(data_root, [_record("https://x.com/OpenAI/status/1", unattributed=True)])

    result = _run(data_root, settings, study)
    assert result["refused"] == 1
    assert result["synced"] == 0
    assert _Sink.last.ingested == []


def test_a_refused_record_is_not_retried_forever(env, tmp_path) -> None:
    data_root, settings = env
    study = _study(tmp_path, drop=True)
    _write(data_root, [_record("https://x.com/OpenAI/status/1", unattributed=True)])

    _run(data_root, settings, study)
    second = _run(data_root, settings, study)
    assert second["refused"] == 0 and second["scanned"] == 0


def test_a_study_without_the_policy_still_syncs_marked_records(env, tmp_path) -> None:
    """AI26's frame is discovery terms, so a marked record is still corpus, not refuse."""
    data_root, settings = env
    study = _study(tmp_path, drop=False)
    _write(data_root, [_record("https://x.com/someone/status/1", unattributed=True)])

    result = _run(data_root, settings, study)
    assert result["synced"] == 1 and result["refused"] == 0


def test_a_hollow_record_holds_the_cursor_so_it_is_retried(env, tmp_path) -> None:
    data_root, settings = env
    study = _study(tmp_path, drop=False)
    _write(
        data_root,
        [
            _record("https://x.com/synth/good"),
            _record("https://x.com/synth/hollow", text=""),
            _record("https://x.com/synth/after"),
        ],
    )

    first = _run(data_root, settings, study)
    assert first["synced"] == 1 and first["status"] == "partial"
    assert "hollow" not in "".join(_Sink.last.ingested)

    second = _run(data_root, settings, study)
    assert second["status"] == "partial", "the same line must be retried, not stepped over"
    assert second["synced"] == 0


def test_a_truncated_file_restarts_from_the_beginning(env, tmp_path) -> None:
    data_root, settings = env
    study = _study(tmp_path, drop=False)
    _write(data_root, [_record("https://x.com/synth/0")])
    cursor = data_root / "state" / distributed_sync.CURSOR_FILE
    cursor.parent.mkdir(parents=True, exist_ok=True)
    cursor.write_text(json.dumps({"files": {"x.jsonl": {"offset": 999999}}}), encoding="utf-8")

    result = _run(data_root, settings, study)
    assert result["synced"] == 1
