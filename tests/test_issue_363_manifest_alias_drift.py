"""Identity-level manifest drift: renames, declared-inactive rows, real changes (#363).

The runtime guard must answer one question: *did the set of sources change?* Three things that
used to read as change are not:

* a row renamed during the FI27 merge that records its former name (`legacy_source_id`, `aliases`);
* a row the tracked manifest declares explicitly inactive (`active = false`, `enabled = false`)
  — documented intent that was never collected;
* field differences inside a row both files carry (a private override such as `priority`).

And two that are:

* a source present in production and absent from the audited manifest;
* an active audited source that production does not carry.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from check_ai26_runtime import compare_config, semantic_drift  # noqa: E402


def _write(tmp_path: Path, name: str, body: str) -> Path:
    path = tmp_path / name
    path.write_text(body, encoding="utf-8")
    return path


TRACKED = """
[[feed]]
name = "hs_ai"
feed_url = "https://www.hs.fi/rss/tuoreimmat.xml"
arena = "parliamentary"

[[feed]]
name = "yle_politics_topic"
feed_url = "https://yle.fi/rss/t/18-38033/fi"
arena = "parliamentary"
active = false
enabled = false
"""


def test_a_recorded_former_name_is_not_a_source_swap(tmp_path: Path) -> None:
    tracked = _write(tmp_path, "tracked.toml", """
[[feed]]
name = "hs_ai"
feed_url = "https://www.hs.fi/rss/tuoreimmat.xml"
aliases = ["fi27_hs_tuoreimmat"]
arena = "parliamentary"
""")
    deployed = _write(tmp_path, "deployed.toml", """
[[feed]]
name = "fi27_hs_tuoreimmat"
feed_url = "https://www.hs.fi/rss/tuoreimmat.xml"
arena = "parliamentary"
legacy_source_id = "hs_ai"
""")
    added, removed, _changed = semantic_drift(tracked, deployed)
    assert added == []
    assert removed == []
    # The guard reports it as a private override, not as drift, so the flag keeps its meaning.
    assert compare_config("ai26.sources.toml", tracked, deployed).ok is True


def test_a_declared_inactive_row_that_production_lacks_is_not_lost_coverage(tmp_path: Path) -> None:
    tracked = _write(tmp_path, "tracked.toml", TRACKED)
    deployed = _write(tmp_path, "deployed.toml", """
[[feed]]
name = "hs_ai"
feed_url = "https://www.hs.fi/rss/tuoreimmat.xml"
arena = "parliamentary"
""")
    _added, removed, _changed = semantic_drift(tracked, deployed)
    assert removed == []


def test_an_active_row_missing_from_production_is_still_reported(tmp_path: Path) -> None:
    tracked = _write(tmp_path, "tracked.toml", """
[[feed]]
name = "valtioneuvosto"
feed_url = "https://valtioneuvosto.fi/feed"
arena = "parliamentary"
""")
    deployed = _write(tmp_path, "deployed.toml", """
[[feed]]
name = "hs_ai"
feed_url = "https://www.hs.fi/rss/tuoreimmat.xml"
arena = "parliamentary"
""")
    _added, removed, _changed = semantic_drift(tracked, deployed)
    assert removed == ["feed:valtioneuvosto"]
    assert compare_config("ai26.sources.toml", tracked, deployed).ok is False


def test_a_source_only_production_collects_is_reported(tmp_path: Path) -> None:
    tracked = _write(tmp_path, "tracked.toml", """
[[feed]]
name = "hs_ai"
feed_url = "https://www.hs.fi/rss/tuoreimmat.xml"
arena = "parliamentary"
""")
    deployed = _write(tmp_path, "deployed.toml", """
[[feed]]
name = "hs_ai"
feed_url = "https://www.hs.fi/rss/tuoreimmat.xml"
arena = "parliamentary"

[[feed]]
name = "sdp_fi"
feed_url = "https://www.sdp.fi/feed/"
arena = "parliamentary"
""")
    added, _removed, _changed = semantic_drift(tracked, deployed)
    assert added == ["feed:sdp_fi"]


def test_field_edits_inside_a_shared_row_are_not_drift(tmp_path: Path) -> None:
    tracked = _write(tmp_path, "tracked.toml", """
[[feed]]
name = "hs_ai"
feed_url = "https://www.hs.fi/rss/tuoreimmat.xml"
priority = "P2"
""")
    deployed = _write(tmp_path, "deployed.toml", """
[[feed]]
name = "hs_ai"
feed_url = "https://www.hs.fi/rss/tuoreimmat.xml"
priority = "P1"
legacy_study = "fi27"
""")
    added, removed, changed = semantic_drift(tracked, deployed)
    assert (added, removed) == ([], [])
    assert changed == ["feed:hs_ai"]
    assert compare_config("ai26.sources.toml", tracked, deployed).ok is True
