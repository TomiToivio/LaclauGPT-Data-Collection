"""AI26 cron installs two entries, and the media one cannot come back by accident (#502).

The installer rewrites its marked crontab block, so a host that once carried the media entry loses it
on the next install — but only if the block no longer contains it. The criterion was explicit: a
text-only *no-op* launcher does not satisfy "media cron disabled".
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "scripts" / "install_cron_ai26.sh"


def _scheduled_lines() -> list[str]:
    """The cron entries the installer writes, ignoring the comments that explain them."""
    return [
        line.strip()
        for line in INSTALLER.read_text(encoding="utf-8").splitlines()
        if line.strip().startswith(("*", "*/")) or line.strip()[:1].isdigit() and "run_ai26_" in line
    ]


def test_the_installed_block_has_no_media_entry() -> None:
    scheduled = "\n".join(_scheduled_lines())
    assert "run_ai26_localhost_media.sh" not in scheduled, (
        "the AI26 cron block must not schedule media collection while the study is text-only"
    )
    assert "run_ai26_localhost_sync.sh" in scheduled
    assert "run_ai26_localhost_collect.sh" in scheduled
    assert len(_scheduled_lines()) == 2


def test_the_block_is_rewritten_rather_than_appended() -> None:
    """A host carrying the old media line loses it only because the marked block is replaced."""
    text = INSTALLER.read_text(encoding="utf-8")
    assert 'BEGIN="' in text and 'END="' in text
    assert "$0==b {skip=1" in text, "installer must strip the previous block before writing"


def test_the_documented_cron_matches_the_installer() -> None:
    doc = (ROOT / "docs/AI26_LOCALHOST_COLLECTION.md").read_text(encoding="utf-8")
    cron_section = doc[doc.index("```cron") : doc.index("```", doc.index("```cron") + 7)]
    assert "run_ai26_localhost_sync.sh" in cron_section
    assert "run_ai26_localhost_collect.sh" in cron_section
    assert "run_ai26_localhost_media.sh" not in cron_section, (
        "the runbook must not document a media cron for a text-only study"
    )
