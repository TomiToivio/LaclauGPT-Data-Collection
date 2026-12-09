#!/usr/bin/env python3
"""RETIRED 2026-12-08 — do not use. The owner discontinued the mail channel.

The daily report goes to Telegram and the private archive. Nothing in the collection
pipeline attempts SMTP or IMAP any more, and a missing mail credential is the intended
state, not a blocker: do not "fix" it by re-supplying a mailbox.

This entry point is kept so that an old wrapper, or an agent that still remembers it,
fails loudly instead of quietly sending mail. The working SMTP implementation is in git
history (any revision before 2026-12-08); reinstating mail is an owner decision, not a
repair, and it is not a "missing credential" to be worked around.
"""

from __future__ import annotations

import argparse
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="RETIRED: the mail channel was discontinued on 2026-12-08. This always refuses.",
    )
    parser.add_argument("--subject", default=None)
    parser.add_argument("--body-file", dest="body_file", default=None)
    parser.add_argument("--to", action="append", default=None)
    parser.parse_args(argv)

    print(
        "REFUSED: the mail channel was discontinued by the owner on 2026-12-08. "
        "Deliver the report through Telegram and the private archive instead.",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
