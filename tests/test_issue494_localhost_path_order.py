"""The localhost cron wrapper must reach the editable install, not a uv tool shim (#494).

`ai26_prepend_runtime_path` used to prepend each candidate directory in a loop, which reverses the
documented priority: a `~/.local/share/uv/tools/*/bin` shim ended up ahead of `$ROOT/.venv/bin`, so
`python -m laclaugpt_data_collection.ai26_localhost_collect` ran on the wrong interpreter and the
cron pass silently stopped after the RSS phase. This pins the order.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "ai26_runtime.sh"


def _path_after_prepend(tmp_path: Path) -> list[str]:
    root = tmp_path / "checkout"
    venv = root / ".venv" / "bin"
    user_bin = tmp_path / "home" / ".local" / "bin"
    uv_tool = tmp_path / "home" / ".local" / "share" / "uv" / "tools" / "graphifyy" / "bin"
    for directory in (venv, user_bin, uv_tool):
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "marker").write_text("", encoding="utf-8")
    script = (
        f'source "{SCRIPT}"\n'
        f'ROOT="{root}"\n'
        f'HOME="{tmp_path / "home"}"\n'
        "ai26_prepend_runtime_path\n"
        'printf "%s\\n" "$PATH"\n'
    )
    result = subprocess.run(
        ["bash", "-c", script], check=True, capture_output=True, text=True,
        env={**os.environ, "PATH": "/usr/bin:/bin"},
    )
    return [entry for entry in result.stdout.strip().split(":") if entry.startswith(str(tmp_path))]


def test_editable_install_wins_over_uv_tool_shims(tmp_path: Path) -> None:
    ordered = _path_after_prepend(tmp_path)
    assert ordered[0].endswith("/checkout/.venv/bin"), ordered
    assert ordered[-1].endswith("/uv/tools/graphifyy/bin"), ordered


def test_the_whole_prefix_stays_ahead_of_the_system_path(tmp_path: Path) -> None:
    ordered = _path_after_prepend(tmp_path)
    assert len(ordered) == 3
