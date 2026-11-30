"""Loopback is the capture contract; a WSL2 guest may bridge it only when asked (#503 follow-up).

On this laptop the browser is Windows Firefox and the backend is WSL, so the two `127.0.0.1`s are
different machines: the extension posts into a void while the backend looks healthy. WSL2 forwards a
listener on `0.0.0.0` to the Windows host's own localhost, which fixes that without the extension
changing a line — but it must never happen by accident.
"""

from __future__ import annotations

import pytest

from laclaugpt_data_collection.capture_server import CaptureServer
from laclaugpt_data_collection.config import Settings
from laclaugpt_data_collection.deployment import validate_profile


def test_the_bridge_is_off_by_default() -> None:
    assert Settings().browser_allow_bridge is False


def test_a_non_loopback_bind_is_refused_without_the_flag(tmp_path) -> None:
    with pytest.raises(ValueError, match="must bind to localhost"):
        CaptureServer(
            study_config=str(tmp_path / "study.yaml"),
            data_root=str(tmp_path),
            host="0.0.0.0",
            port=0,
            project_id="ai26",
        )


def test_profile_validation_follows_the_same_rule() -> None:
    bridged = Settings(
        browser="firefox-local", browser_host="0.0.0.0", browser_allow_bridge=True,
        record_backend="csv", cache_backend="memory",
    )
    assert "firefox-local browser capture must bind to localhost" not in validate_profile(bridged)
    unbridged = Settings(
        browser="firefox-local", browser_host="0.0.0.0", browser_allow_bridge=False,
        record_backend="csv", cache_backend="memory",
    )
    assert "firefox-local browser capture must bind to localhost" in validate_profile(unbridged)
