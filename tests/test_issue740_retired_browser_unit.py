"""Issue #740: the retired FI27 browser unit must be visible to the health unit section.

The capture backend and the browser are separate units. `fi27-capture` was in the retired list and the
browser was not, so a live Firefox pointed at a port with no listener survived 28 h while the machine
state read green. These tests pin the unit into the retired set and pin the warning that fires when it
is started again.
"""

from __future__ import annotations

import subprocess

from tools import collection_health


class _Result:
    def __init__(self, stdout: str) -> None:
        self.stdout = stdout


def test_the_browser_unit_is_declared_retired():
    """A retired unit outside the list is invisible to every later check."""
    assert "fi27-browser.service" in collection_health.RETIRED_UNITS


def test_an_active_retired_browser_unit_warns(monkeypatch):
    def fake_run(argv, **_kwargs):
        unit = argv[-1]
        if unit == "fi27-browser.service":
            return _Result("active" if argv[2] == "is-active" else "disabled")
        return _Result("inactive" if argv[2] == "is-active" else "disabled")

    monkeypatch.setattr(subprocess, "run", fake_run)
    warnings: list[str] = []
    state = collection_health.unit_section(warnings)
    assert state["fi27-browser.service"]["active"] == "active"
    assert any("fi27-browser.service" in w and "still active" in w for w in warnings)


def test_an_inactive_retired_browser_unit_is_silent(monkeypatch):
    def fake_run(_argv, **_kwargs):
        return _Result("inactive" if _argv[2] == "is-active" else "disabled")

    monkeypatch.setattr(subprocess, "run", fake_run)
    warnings: list[str] = []
    collection_health.unit_section(warnings)
    assert not any("fi27-browser" in w for w in warnings)


def test_the_live_units_are_not_treated_as_retired():
    """ai26 capture must never be reported as a retired unit, however the list grows."""
    for unit in collection_health.UNITS:
        assert unit not in collection_health.RETIRED_UNITS
