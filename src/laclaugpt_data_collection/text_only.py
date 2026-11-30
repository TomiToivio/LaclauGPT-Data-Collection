"""AI26 runs text-only until multimodality is authorised (#491).

Tomi's directive of 2026-11-30: AI26 collects and analyses text, metadata and provenance. It must not fetch,
queue, upload or persist media binaries, must not write raw-object blobs to Allas, and must not require
object-store credentials, quota or network access to run. Multimodality stays dormant behind this switch.

The switch is deliberately project-scoped and defaults to *on* for AI26, because the failure it removes is
silent: with an object store configured, a quota refusal is written into `provenance.metadata.raw_capture_pending`
on every record, so the corpus quietly accumulates "raw evidence pending" markers that nothing will ever
resolve. Setting `LACLAUGPT_AI26_TEXT_ONLY=0` restores the object-store path for a future authorisation; it is
the only way to turn multimodality back on, and it is an explicit act.
"""

from __future__ import annotations

import os

__all__ = ["TEXT_ONLY_ENV", "TEXT_ONLY_PROJECTS", "text_only"]

TEXT_ONLY_ENV = "LACLAUGPT_AI26_TEXT_ONLY"

#: Projects whose active runtime is text-only. EP24 is explicitly outside #491 and keeps its own policy.
TEXT_ONLY_PROJECTS = frozenset({"ai26"})

_FALSEY = frozenset({"0", "false", "no", "off", "disabled"})


def text_only(*, project_id: str = "", environ: dict[str, str] | None = None) -> bool:
    """Whether this project's runtime must avoid media binaries and object storage.

    ``project_id`` is read from settings rather than hard-coded at each call site so a non-AI26 project —
    EP24, or a future study — is unaffected by an AI26 directive.
    """
    env = os.environ if environ is None else environ
    override = (env.get(TEXT_ONLY_ENV) or "").strip().casefold()
    if override in _FALSEY:
        return False
    if override:
        return True
    return (project_id or "").strip().casefold() in TEXT_ONLY_PROJECTS
