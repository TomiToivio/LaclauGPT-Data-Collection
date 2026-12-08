"""AI26 Firefox capture must run on a host without MongoDB or Allas (#378).

The Brazil26 backend already degraded to a local-only profile; the AI26 backend constructed
``JsonlDistributedMirror`` unconditionally, so on a workstation with no MongoDB URI it died at
startup and the Firefox extension could never be pointed at AI26. These tests pin the split:
a local profile builds no mirror, a distributed profile still does.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from laclaugpt_data_collection import ai26_browser  # noqa: E402


class _Settings:
    def __init__(self, distributed: bool) -> None:
        self.distributed_requested = distributed
        # #568: a distributed mirror is told which collection it belongs to, and the TikTok
        # pilot is the only thing that sets it. Both are real Settings fields.
        self.ai26_tiktok_pilot = False
        self.ai26_parliamentary_media = False
        self.ai26_collection_id = ""

    @property
    def ai26_media_enabled(self) -> bool:
        """What the browser reads: any AI26 media plane switched on (#568, #651)."""
        return self.ai26_tiktok_pilot or self.ai26_parliamentary_media


def test_local_profile_builds_no_mirror() -> None:
    assert ai26_browser._mirror_if_distributed(
        _Settings(False), "study.yaml", "/tmp/data", 1.0
    ) is None


def test_distributed_profile_still_builds_the_mirror(monkeypatch) -> None:
    built: dict[str, object] = {}

    class FakeMirror:
        def __init__(self, settings, *, study_config, data_root, interval_seconds, collection_id):
            built.update(
                study=study_config,
                root=data_root,
                interval=interval_seconds,
                collection_id=collection_id,
            )

    monkeypatch.setattr(ai26_browser, "JsonlDistributedMirror", FakeMirror)
    mirror = ai26_browser._mirror_if_distributed(
        _Settings(True), "study.yaml", "/tmp/data", 2.5
    )
    assert isinstance(mirror, FakeMirror)
    assert built == {
        "study": "study.yaml",
        "root": "/tmp/data",
        "interval": 2.5,
        "collection_id": "",  # #568: no TikTok pilot, so no collection id
    }
