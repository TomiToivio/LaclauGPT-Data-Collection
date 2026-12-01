"""Issue #552: make consecutive collection failures visible.

The wrapper called the runtime guard and exited with status 2 for twelve
consecutive hourly ticks. The guard worked; the missing piece was a signal. These
tests pin the state transition (failure increments, success resets), the
staleness check used by the daily maintenance reader, and the real wrapper path
against stubbed binaries.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "scripts" / "check_ai26_collection_health.py"


def _load_helper():
    spec = importlib.util.spec_from_file_location("check_ai26_collection_health", HELPER)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_two_consecutive_failures_alert_and_success_resets(tmp_path: Path) -> None:
    health = _load_helper()
    state = tmp_path / "health.json"
    now = datetime(2026, 12, 1, 4, 0, tzinfo=timezone.utc)

    first = health.record_tick(state, 2, now=now, threshold=2)
    assert first["consecutive_failures"] == 1
    assert "alert" not in first

    second = health.record_tick(state, 2, now=now + timedelta(hours=1), threshold=2)
    assert second["consecutive_failures"] == 2
    assert second["alert"] is True

    recovered = health.record_tick(state, 0, now=now + timedelta(hours=2), threshold=2)
    assert recovered["consecutive_failures"] == 0
    assert "alert" not in recovered
    assert recovered["last_success_at"]


def test_check_fails_when_last_success_is_stale(tmp_path: Path) -> None:
    health = _load_helper()
    state = tmp_path / "health.json"
    now = datetime(2026, 12, 1, 4, 0, tzinfo=timezone.utc)
    health.record_tick(state, 0, now=now, threshold=2)

    fresh = health.evaluate(state, now=now + timedelta(hours=1), threshold=2, stale_hours=2.5)
    assert fresh["ok"] is True

    stale = health.evaluate(state, now=now + timedelta(hours=3), threshold=2, stale_hours=2.5)
    assert stale["ok"] is False
    assert "last successful tick" in stale["reason"]


def test_missing_state_is_a_visible_alert(tmp_path: Path) -> None:
    health = _load_helper()
    verdict = health.evaluate(tmp_path / "missing.json")
    assert verdict["ok"] is False
    assert "no collection health state" in verdict["reason"]


def _setup_checkout(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    """Build a synthetic checkout with the real wrapper/helper and a stub Python."""
    root = tmp_path / "canonical checkout"
    scripts = root / "scripts"
    scripts.mkdir(parents=True)
    shutil.copy(ROOT / "scripts" / "run_ai26_laskin_collect.sh", scripts / "run_ai26_laskin_collect.sh")
    shutil.copy(HELPER, scripts / "check_ai26_collection_health.py")

    bins = root / ".venv" / "bin"
    bins.mkdir(parents=True)
    stub = bins / "python"
    stub.write_text(
        "#!/bin/bash\n"
        'printf "%s\\n" "$@" >> "$RUNNER_CALL_LOG"\n'
        'if [[ "$1" == *check_ai26_collection_health.py ]]; then exec "$REAL_PYTHON" "$@"; fi\n'
        '[[ "$1" == *check_ai26_runtime.py ]] && { echo \'{"stale":false,"blocking":false,"status":"in_sync"}\'; exit 0; }\n'
        'exit "${STUB_RUNNER_STATUS:-0}"\n',
        encoding="utf-8",
    )
    stub.chmod(0o755)

    config = root / "data" / "config"
    config.mkdir(parents=True)
    (config / "ai26.yaml").write_text("study: ai26\n", encoding="utf-8")
    (config / "ai26.sources.toml").write_text("# synthetic manifest\n", encoding="utf-8")
    env_file = tmp_path / "synthetic.env"
    env_file.write_text("", encoding="utf-8")

    env = {k: v for k, v in os.environ.items() if not k.startswith("LACLAUGPT_")}
    env.update(
        LACLAUGPT_ENV_FILE=str(env_file),
        LACLAUGPT_AI26_STUDY_CONFIG=str(config / "ai26.yaml"),
        LACLAUGPT_AI26_SOURCE_MANIFEST=str(config / "ai26.sources.toml"),
        LACLAUGPT_AI26_COLLECT_LOCK=str(root / "data" / "tmp" / "collect.lock"),
        LACLAUGPT_AI26_COLLECT_HEALTH=str(root / "data" / "status" / "collect.health.json"),
        RUNNER_CALL_LOG=str(tmp_path / "runner.calls"),
        REAL_PYTHON=sys.executable,
    )
    return root, env


def test_wrapper_emits_alert_after_two_failed_ticks(tmp_path: Path) -> None:
    root, env = _setup_checkout(tmp_path)
    env["STUB_RUNNER_STATUS"] = "2"

    first = subprocess.run(
        ["bash", str(root / "scripts" / "run_ai26_laskin_collect.sh")],
        cwd=tmp_path,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert first.returncode == 2
    assert "AI26 COLLECTION ALERT" not in first.stderr

    second = subprocess.run(
        ["bash", str(root / "scripts" / "run_ai26_laskin_collect.sh")],
        cwd=tmp_path,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert second.returncode == 2
    assert "AI26 COLLECTION ALERT" in second.stderr
    assert "2 consecutive non-zero ticks" in second.stderr

    state = json.loads((root / "data" / "status" / "collect.health.json").read_text(encoding="utf-8"))
    assert state["consecutive_failures"] == 2
    assert state["alert"] is True

    env["STUB_RUNNER_STATUS"] = "0"
    recovered = subprocess.run(
        ["bash", str(root / "scripts" / "run_ai26_laskin_collect.sh")],
        cwd=tmp_path,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert recovered.returncode == 0
    state = json.loads((root / "data" / "status" / "collect.health.json").read_text(encoding="utf-8"))
    assert state["consecutive_failures"] == 0
    assert state["last_status"] == 0
