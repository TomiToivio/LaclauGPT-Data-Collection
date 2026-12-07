#!/usr/bin/env python3
"""Send the daily collection report by email through the existing Hermes SMTP settings.

Credentials are read from `~/.hermes/.env` (EMAIL_ADDRESS / EMAIL_PASSWORD /
EMAIL_SMTP_HOST / EMAIL_SMTP_PORT). They are never printed, logged or echoed: this
script fails with the *name* of a missing setting, not its value.

Usage:
    .venv/bin/python tools/send_daily_email.py --subject "..." --body-file report.md
    .venv/bin/python tools/send_daily_email.py --subject "..." --body-file r.md --to a@b
"""

from __future__ import annotations

import argparse
import smtplib
import ssl
import sys
from email.message import EmailMessage
from pathlib import Path

ENV_PATH = Path.home() / ".hermes" / ".env"
DEFAULT_RECIPIENTS = ("tomi.toivio@helsinki.fi", "tomi.olavi.toivio@gmail.com")


def load_settings() -> dict[str, str]:
    values: dict[str, str] = {}
    if not ENV_PATH.is_file():
        return values
    for line in ENV_PATH.read_text(errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip("'\"")
    return values


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--subject", required=True)
    parser.add_argument("--body-file", required=True, help="markdown/text file to send as the body")
    parser.add_argument("--to", action="append", default=None, help="recipient (repeatable)")
    args = parser.parse_args(argv)

    settings = load_settings()
    required = ("EMAIL_ADDRESS", "EMAIL_PASSWORD", "EMAIL_SMTP_HOST", "EMAIL_SMTP_PORT")
    missing = [name for name in required if not settings.get(name)]
    if missing:
        print(f"email not configured; missing in {ENV_PATH}: {', '.join(missing)}", file=sys.stderr)
        return 3

    body_path = Path(args.body_file)
    if not body_path.is_file():
        print(f"body file missing: {body_path}", file=sys.stderr)
        return 2

    recipients = args.to or list(DEFAULT_RECIPIENTS)
    message = EmailMessage()
    message["Subject"] = args.subject
    message["From"] = settings["EMAIL_ADDRESS"]
    message["To"] = ", ".join(recipients)
    message.set_content(body_path.read_text(encoding="utf-8"))

    host = settings["EMAIL_SMTP_HOST"]
    port = int(settings["EMAIL_SMTP_PORT"])
    context = ssl.create_default_context()
    with smtplib.SMTP(host, port, timeout=45) as smtp:
        smtp.starttls(context=context)
        smtp.login(settings["EMAIL_ADDRESS"], settings["EMAIL_PASSWORD"])
        smtp.send_message(message)

    print(f"sent to {', '.join(recipients)} via {host}:{port}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
