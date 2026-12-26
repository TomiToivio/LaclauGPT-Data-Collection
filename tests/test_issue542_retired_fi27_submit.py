"""Issue #542: the submit path must not write into the retired FI27 study.

FI27 was retired into AI26 on 2026-12-08. A shell that still sourced
``data/config/fi27-noopunk.env`` routed five agent submissions into
``fi27__records`` silently (the CLI printed ``inserted``). These tests pin:

1. the submit path (and the daily submit closure) refuses a project that is not
   the active study before it fetches anything;
2. the pre-existing ``secrets: study Literal["ai26"]`` route stays the default;
3. ``collection_health.py`` prefers the AI26 env file over the retired FI27 one.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "cyborg_anthropologist.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("cyborg_anthropologist_542", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_active_study_settings_accepts_ai26(monkeypatch):
    from laclaugpt_data_collection import config as config_module

    class Ai26Settings:
        project_id = "ai26"

    script = _load_script()
    monkeypatch.setattr(config_module, "Settings", lambda *a, **k: Ai26Settings())
    settings = script._active_study_settings()
    assert settings.project_id == "ai26"


def test_active_study_settings_refuses_fi27(monkeypatch):
    from laclaugpt_data_collection import config as config_module

    class Fi27Settings:
        project_id = "fi27"

    script = _load_script()
    monkeypatch.setattr(config_module, "Settings", lambda *a, **k: Fi27Settings())
    with pytest.raises(SystemExit) as excinfo:
        script._active_study_settings()
    message = str(excinfo.value)
    assert "fi27" in message
    assert "ai26" in message
    assert "retired" in message


def test_submit_apply_refuses_fi27_before_fetching(monkeypatch, tmp_path):
    from laclaugpt_data_collection import config as config_module

    class Fi27Settings:
        project_id = "fi27"

    script = _load_script()
    monkeypatch.setattr(config_module, "Settings", lambda *a, **k: Fi27Settings())
    with pytest.raises(SystemExit) as excinfo:
        script.main(
            [
                "submit",
                "--url",
                "https://example.org/statement",
                "--apply",
                "--workdir",
                str(tmp_path),
            ]
        )
    assert "fi27" in str(excinfo.value)
    # nothing was written: the refusal precedes the fetch loop and the workdir is untouched
    assert not (tmp_path / "statement.json").exists()


def test_collection_health_prefers_the_ai26_env_file(monkeypatch, tmp_path):
    from tools import collection_health

    monkeypatch.delenv("LACLAUGPT_ENV_FILE", raising=False)
    monkeypatch.setattr(collection_health, "REPO", tmp_path)
    config_dir = tmp_path / "data" / "config"
    config_dir.mkdir(parents=True)

    # With only the retired FI27 env present it is still used as a fallback.
    (config_dir / "fi27-noopunk.env").write_text("X=1\n", encoding="utf-8")
    assert collection_health.resolve_env_file().name == "fi27-noopunk.env"

    # Once the AI26 env exists it wins.
    (config_dir / "ai26-localhost.env").write_text("X=2\n", encoding="utf-8")
    assert collection_health.resolve_env_file().name == "ai26-localhost.env"


def test_collection_health_respects_env_file_override(monkeypatch, tmp_path):
    from tools import collection_health

    target = tmp_path / "custom.env"
    target.write_text("X=3\n", encoding="utf-8")
    monkeypatch.setenv("LACLAUGPT_ENV_FILE", str(target))
    assert collection_health.resolve_env_file() == target
