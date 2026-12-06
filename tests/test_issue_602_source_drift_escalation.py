"""Issue #602: source-manifest drift must escalate, not stay invisible.

The runtime verdict keeps drift non-blocking for collection (a declared-but-
undeployed stratum is a sampling fact, not a runtime fault) but names it in
``escalations`` so the wrapper log and health reader surface it.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check_ai26_runtime.py"


def run(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True, text=True, check=False, cwd=cwd,
    )


def make_root(tmp_path: Path, *, deployed_extra: str = "") -> Path:
    (tmp_path / "configs" / "studies").mkdir(parents=True)
    (tmp_path / "data" / "config").mkdir(parents=True)
    tracked = '[[feed]]\nname = "a"\nfeed_url = "https://example.org/a.xml"\n'
    deployed = tracked + deployed_extra
    (tmp_path / "configs" / "studies" / "ai26.sources.example.toml").write_text(tracked, encoding="utf-8")
    (tmp_path / "data" / "config" / "ai26.sources.toml").write_text(deployed, encoding="utf-8")
    (tmp_path / "configs" / "studies" / "ai26.example.yaml").write_text("project_id: ai26\n", encoding="utf-8")
    (tmp_path / "data" / "config" / "ai26.yaml").write_text("project_id: ai26\n", encoding="utf-8")
    return tmp_path


def test_manifest_drift_is_escalated_but_not_blocking(tmp_path: Path):
    root = make_root(tmp_path, deployed_extra='\n[[feed]]\nname = "extra"\nfeed_url = "https://example.org/extra.xml"\n')
    result = run("--root", str(root), "--checkout", str(root), "--json", cwd=root)
    verdict = json.loads(result.stdout)
    assert verdict["source_manifest_drift"] is True
    assert verdict["escalations"], "drift must be named, not silent"
    assert any("source manifest drift" in item for item in verdict["escalations"])
    assert not any("ai26.sources.toml" in reason for reason in verdict["blocking_reasons"]), (
        "manifest drift must not stop collection"
    )
    assert result.returncode in (1, 2)


def test_in_sync_manifest_has_no_escalation(tmp_path: Path):
    root = make_root(tmp_path)
    result = run("--root", str(root), "--checkout", str(root), "--json", cwd=root)
    verdict = json.loads(result.stdout)
    assert verdict["source_manifest_drift"] is False
    assert verdict["escalations"] == []


def test_human_output_prints_escalation_line(tmp_path: Path):
    root = make_root(tmp_path, deployed_extra='\n[[feed]]\nname = "extra"\nfeed_url = "https://example.org/extra.xml"\n')
    result = run("--root", str(root), "--checkout", str(root), cwd=root)
    assert "runtime ESCALATION: source manifest drift" in result.stdout
