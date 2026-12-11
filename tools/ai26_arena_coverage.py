#!/usr/bin/env python3
"""CLI for the generated AI26 arena coverage block (#666).

    python tools/ai26_arena_coverage.py            # print the block and its findings
    python tools/ai26_arena_coverage.py --write    # rewrite the block in docs/AI26_STUDY_CONSOLIDATION.md
    python tools/ai26_arena_coverage.py --check-strict   # what CI runs

The logic lives in ``laclaugpt_data_collection.ai26_arena_coverage`` so it can be imported by tests;
this wrapper only exists so a scheduled job can call the tool without activating the package.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from laclaugpt_data_collection.ai26_arena_coverage import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
