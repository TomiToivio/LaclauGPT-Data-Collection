"""A post from a declared account counts even when the browser sat on the home timeline (#494, #503).

Scrolling X happens on `/home`, so the page URL names no account and every capture used to land in
the unattributed bucket — the study looked empty while the store was filling. The author is in the
payload, so that is what attribution follows; a genuinely unknown author still stays unattributed.
"""

from __future__ import annotations

from typing import Any

from laclaugpt_data_collection.capture_server import author_account_row

DECLARED = {"PauseAI": {"name": "PauseAI", "handle": "PauseAI", "arena": "grassroots"}}


def _resolve(platform: str, url: str) -> dict[str, Any] | None:
    """Stands in for the shared `match_account` lookup, which normalises handle case."""
    handle = url.rsplit("/", 1)[-1].casefold()
    return next((row for name, row in DECLARED.items() if name.casefold() == handle), None)


def _record(author: str) -> dict[str, Any]:
    return {"source": {"author": author, "raw_metadata": {}}}


def test_an_at_prefixed_author_matches_the_declared_account() -> None:
    row = author_account_row(_record("@PauseAI"), "x", _resolve)
    assert row is not None and row["arena"] == "grassroots"


def test_the_lookup_is_left_to_the_resolver() -> None:
    assert author_account_row(_record("pauseai"), "x", _resolve) is not None


def test_an_unknown_author_yields_no_attribution() -> None:
    assert author_account_row(_record("SomeStranger"), "x", _resolve) is None


def test_a_record_without_an_author_is_not_attributed() -> None:
    assert author_account_row({"source": {}}, "x", _resolve) is None
    assert author_account_row({}, "x", _resolve) is None
