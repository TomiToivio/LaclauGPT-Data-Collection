"""An open-ended study window must not error the health window section (#813).

The study YAML may omit ``window.end`` (or set it to null): continuous collection is the
intended production state. Before this fix ``window_section()`` fed the string ``'None'`` to
``date.fromisoformat``, so the whole ``windows`` section reported a ValueError instead of the
open-ended state. These tests use synthetic YAML files only.
"""

from __future__ import annotations

from datetime import date, timedelta

from tools import collection_health as ch


def _study(tmp_path, body: str):
    path = tmp_path / "study.private.yaml"
    path.write_text(body, encoding="utf-8")
    return path


def test_missing_window_end_is_open_ended(tmp_path, monkeypatch):
    cfg = _study(tmp_path, "window:\n  start: 2026-12-08\n")
    monkeypatch.setattr(ch, "STUDY_CONFIGS", {"ai26": cfg})
    warnings: list[str] = []
    out = ch.window_section(warnings)
    assert out["ai26"] == {"start": "2026-12-08", "end": "open-ended", "days_remaining": None}
    assert warnings == []


def test_null_window_end_is_open_ended(tmp_path, monkeypatch):
    cfg = _study(tmp_path, "window:\n  start: 2026-12-08\n  end: null\n")
    monkeypatch.setattr(ch, "STUDY_CONFIGS", {"ai26": cfg})
    warnings: list[str] = []
    out = ch.window_section(warnings)
    assert out["ai26"]["end"] == "open-ended"
    assert out["ai26"]["days_remaining"] is None
    assert warnings == []


def test_dated_window_still_counts_down_and_warns_under_60_days(tmp_path, monkeypatch):
    soon = date.today() + timedelta(days=10)
    cfg = _study(tmp_path, f"window:\n  start: 2026-01-01\n  end: {soon.isoformat()}\n")
    monkeypatch.setattr(ch, "STUDY_CONFIGS", {"ai26": cfg})
    warnings: list[str] = []
    out = ch.window_section(warnings)
    assert out["ai26"]["end"] == soon.isoformat()
    assert out["ai26"]["days_remaining"] == 10
    assert any("collection window ends" in w for w in warnings)
