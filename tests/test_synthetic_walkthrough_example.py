"""The synthetic collection walkthrough runs offline and prints its documented output."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "examples" / "synthetic_walkthrough" / "collect_one_record.py"


def test_walkthrough_prints_the_documented_steps() -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        cwd=REPO,
        env={"PYTHONPATH": str(REPO / "src")},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert lines[0] == "acquired: platform=rss language=en"
    assert lines[1] == "completeness: feed_excerpt chars=87"
    assert lines[2] == "timestamp: Fri, 02 Jan 2027 08:15:00 +0000"
    assert lines[3].startswith("dedup_key: rss ")
    assert lines[4] == "storage: first_insert=True duplicate_insert=False rows=1"
    assert (
        lines[5]
        == "handoff: status=ready reason=source_ready published_at=2027-01-02T08:15:00+00:00"
    )
    assert lines[6] == "excluded: status=excluded reason=missing_source_publication_time"
