"""Verify that the shipped Firefox extension can create file-drop captures (#494)."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def test_firefox_download_fallback_is_present_and_opt_in() -> None:
    manifest = json.loads((ROOT / "browser/firefox/manifest.json").read_text(encoding="utf-8"))
    script = (ROOT / "browser/firefox/capture.js").read_text(encoding="utf-8")
    assert "downloads" in manifest["permissions"]
    assert "capture_file_fallback: false" in script
    assert "browser.downloads.download" in script
    assert "ai26-captures/" in script
    assert "await fileDropCapture(payload)" in script
