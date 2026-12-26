"""Issue #542: agent submits must not land in the retired fi27__records collection."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "cyborg_anthropologist.py"


def _load():
    spec = importlib.util.spec_from_file_location("cyborg_anthropologist_542", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_fi27_submit_is_refused():
    mod = _load()
    with pytest.raises(SystemExit) as exc:
        mod._refuse_retired_project("fi27")
    assert "retired" in str(exc.value).lower()


def test_ai26_submit_passes_the_guard():
    mod = _load()
    mod._refuse_retired_project("ai26")  # must not raise


def test_collection_health_points_at_the_ai26_env():
    text = (ROOT / "tools" / "collection_health.py").read_text()
    line = next(l for l in text.splitlines() if l.startswith("ENV_FILE"))
    assert "ai26-localhost.env" in line
    assert "fi27-noopunk.env" not in line
