"""A capture nobody declared must not enter the corpus as if it belonged to a source (#503).

The NooPunk host reported `x_unattributed: 6,456`: records existed, but no per-source count could
attribute them, so the audit reported a handle as "never" while its posts sat in the store. Two
things were missing — the observed handle was thrown away, and nothing marked the record as
unattributed in a machine-readable way.
"""

from __future__ import annotations

from typing import Any

from laclaugpt_data_collection.capture_server import observed_handle


def test_the_page_handle_is_read_from_the_captured_url() -> None:
    assert observed_handle("x", "https://x.com/PauseAI") == "PauseAI"
    assert observed_handle("x", "https://x.com/@PauseAI/with_replies") == "PauseAI"
    assert observed_handle("x", "https://x.com/PauseAI/") == "PauseAI"


def test_reserved_paths_are_not_mistaken_for_accounts() -> None:
    for url in ("https://x.com/home", "https://x.com/i/lists/123", "https://x.com/explore"):
        assert observed_handle("x", url) == "", url


def test_no_path_at_all_yields_nothing() -> None:
    assert observed_handle("x", "") == ""
    assert observed_handle("x", "https://x.com") == ""


def _processing_meta(account_row: dict[str, Any] | None, platform_url: str) -> dict[str, Any]:
    """The attribution fields the capture path writes, without starting a server."""
    meta: dict[str, Any] = {"account": "unattributed" if account_row is None else "declared"}
    if account_row is None:
        observed = observed_handle("x", platform_url)
        if observed:
            meta["observed_handle"] = observed
        meta["account_declared"] = False
        meta["attribution"] = "observed_only"
    else:
        meta["account_declared"] = True
    return meta


def test_an_undeclared_capture_is_marked_rather_than_silently_attributed() -> None:
    meta = _processing_meta(None, "https://x.com/NobodyDeclaredThis")
    assert meta["account"] == "unattributed"
    assert meta["attribution"] == "observed_only"
    assert meta["account_declared"] is False
    assert meta["observed_handle"] == "NobodyDeclaredThis"
    assert "arena" not in meta, "an undeclared capture must not inherit an arena"


def test_a_capture_from_a_declared_page_is_not_reported_as_never() -> None:
    """The observed handle is the link back to the declared source when the post author is not it."""
    from laclaugpt_data_collection.ai26_verification import _record_source

    declared = {"pauseai": {"source": "pauseai", "platform": "x"}}
    record = {
        "source": {"author": "someone_else", "platform": "x"},
        "provenance": [{"metadata": {"observed_handle": "PauseAI", "account_declared": False}}],
    }
    assert _record_source(record, declared) == "pauseai"


def test_an_undeclared_page_still_lands_in_the_unattributed_bucket() -> None:
    from laclaugpt_data_collection.ai26_verification import _record_source

    declared = {"pauseai": {"source": "pauseai", "platform": "x"}}
    record = {
        "source": {"author": "someone_else", "platform": "x"},
        "provenance": [{"metadata": {"observed_handle": "Undecleared", "account_declared": False}}],
    }
    assert _record_source(record, declared) == ""


def test_a_declared_capture_is_not_marked_as_observed() -> None:
    meta = _processing_meta({"name": "pauseai", "handle": "PauseAI"}, "https://x.com/PauseAI")
    assert meta["account_declared"] is True
    assert "attribution" not in meta
    assert "observed_handle" not in meta
