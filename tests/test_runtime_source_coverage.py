"""Coverage drift must be visible without stopping healthy sources."""
import importlib.util
import json
import sys
from pathlib import Path


def test_source_manifest_drift_is_an_explicit_nonblocking_alert(monkeypatch, capsys, tmp_path):
    path = Path(__file__).resolve().parents[1] / "scripts/check_ai26_runtime.py"
    spec = importlib.util.spec_from_file_location("runtime_coverage_check", path)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "collect", lambda *args, **kwargs: [
        module.Finding("ai26.sources.toml", False, "drift: added 6"),
    ])
    assert module.main(["--root", str(tmp_path), "--json"]) == 1
    captured = capsys.readouterr()
    verdict = json.loads(captured.out)
    assert verdict["coverage_alerts"] == ["drift: added 6"]
    assert verdict["blocking"] is False
    assert "SOURCE COVERAGE ALERT" in captured.err
