"""Synthetic tests for scoped capture tokens (umbrella #328 §1, issue #749).

Offline: HMAC only, no HTTP, no storage. What is protected here is the property the remote-capture plan
depends on — a token names a researcher, a project, a dataset and one session, expires quickly, can be
revoked, and is refused *before* anything reads its claims if the signature does not verify.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from laclaugpt_data_collection.de_access import (
    DEFAULT_TTL_SECONDS,
    MAX_TTL_SECONDS,
    AccessDenied,
    TokenError,
    mint_token,
    token_id_of,
    verify_token,
)

SECRET = "not-a-real-secret-0123456789"
NOW = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
SCOPE = dict(researcher="tomi", project="ai26", dataset="tiktok-de", session_id="a" * 32)
MEMBERSHIPS = {"ai26": ["tomi"], "fi27": ["tomi"]}


def mint(**overrides) -> str:
    values = dict(secret=SECRET, now=NOW, token_id="revocable-1", **SCOPE)
    values.update(overrides)
    return mint_token(**values)


def test_a_minted_token_verifies_into_a_scoped_grant() -> None:
    grant = verify_token(mint(), secret=SECRET, now=NOW, memberships=MEMBERSHIPS)
    assert grant.researcher == "tomi"
    assert (grant.project, grant.dataset, grant.session_id) == ("ai26", "tiktok-de", "a" * 32)
    grant.require_scope(project="ai26", dataset="tiktok-de", session_id="a" * 32)


def test_the_default_lifetime_is_fifteen_minutes() -> None:
    grant = verify_token(mint(), secret=SECRET, now=NOW)
    assert DEFAULT_TTL_SECONDS == 900
    assert grant.expires_at - grant.issued_at == timedelta(seconds=DEFAULT_TTL_SECONDS)


def test_lifetimes_outside_the_budget_are_refused() -> None:
    with pytest.raises(TokenError):
        mint(ttl_seconds=0)
    with pytest.raises(TokenError, match="between"):
        mint(ttl_seconds=MAX_TTL_SECONDS + 1)


def test_a_token_without_a_secret_or_a_scope_is_not_minted() -> None:
    with pytest.raises(TokenError, match="secret"):
        mint(secret="")
    for field in ("researcher", "project", "dataset", "session_id"):
        with pytest.raises(TokenError, match=field):
            mint(**{field: "  "})


def test_an_expired_token_is_refused() -> None:
    token = mint(ttl_seconds=60)
    with pytest.raises(AccessDenied, match="expired"):
        verify_token(token, secret=SECRET, now=NOW + timedelta(seconds=60))


def test_expiry_has_no_slack_even_by_a_second() -> None:
    token = mint(ttl_seconds=60)
    with pytest.raises(AccessDenied):
        verify_token(token, secret=SECRET, now=NOW + timedelta(seconds=61))


def test_a_token_issued_in_the_future_is_refused() -> None:
    token = mint(now=NOW + timedelta(minutes=10))
    with pytest.raises(AccessDenied, match="future"):
        verify_token(token, secret=SECRET, now=NOW)


def test_a_tampered_payload_is_refused_before_its_claims_are_read() -> None:
    version, payload, signature = mint().split(".")
    flipped = ("A" if payload[0] != "A" else "B") + payload[1:]
    with pytest.raises(TokenError, match="signature"):
        verify_token(f"{version}.{flipped}.{signature}", secret=SECRET, now=NOW)


def test_another_secret_cannot_verify_the_token() -> None:
    with pytest.raises(TokenError, match="signature"):
        verify_token(mint(), secret="a-different-secret", now=NOW)


def test_a_revoked_token_is_refused_and_the_handle_comes_from_the_token() -> None:
    token = mint()
    handle = token_id_of(token)
    assert handle == "revocable-1"
    with pytest.raises(AccessDenied, match="revoked"):
        verify_token(token, secret=SECRET, now=NOW, revoked={handle})
    # Another token's revocation does not affect this one.
    verify_token(token, secret=SECRET, now=NOW, revoked={"someone-else"})


def test_a_valid_token_for_a_project_the_researcher_is_not_in_is_still_refused() -> None:
    token = mint(project="ep24", dataset="tiktok-de")
    with pytest.raises(AccessDenied, match="not a member"):
        verify_token(token, secret=SECRET, now=NOW, memberships={"ai26": ["tomi"]})
    # And an unknown project is not a member list either.
    with pytest.raises(AccessDenied, match="not a member"):
        verify_token(token, secret=SECRET, now=NOW, memberships={})


def test_a_token_for_another_project_dataset_or_session_is_refused() -> None:
    grant = verify_token(mint(), secret=SECRET, now=NOW, memberships=MEMBERSHIPS)
    with pytest.raises(AccessDenied, match="scoped to ai26/tiktok-de"):
        grant.require_scope(project="fi27", dataset="tiktok-de", session_id="a" * 32)
    with pytest.raises(AccessDenied, match="scoped to ai26/tiktok-de"):
        grant.require_scope(project="ai26", dataset="instagram-de", session_id="a" * 32)
    with pytest.raises(AccessDenied, match="different session"):
        grant.require_scope(project="ai26", dataset="tiktok-de", session_id="b" * 32)


@pytest.mark.parametrize("token", ["", "nope", "de0.abc.def", "de1.onlytwo", "de1..", "de1.a.b.c"])
def test_a_token_that_is_not_ours_is_refused(token: str) -> None:
    with pytest.raises(TokenError):
        verify_token(token, secret=SECRET, now=NOW)


def test_a_verification_failure_cannot_print_the_token() -> None:
    token = mint()
    with pytest.raises(TokenError) as denied:
        verify_token(token + "x", secret=SECRET, now=NOW)
    assert token not in str(denied.value)
    grant = verify_token(token, secret=SECRET, now=NOW)
    assert token not in repr(grant)


def test_the_same_claims_mint_the_same_token_and_different_ones_do_not() -> None:
    assert mint() == mint()
    assert mint(token_id="another") != mint()
    assert mint(now=NOW + timedelta(seconds=1)) != mint()


def test_token_ids_are_random_when_the_caller_does_not_supply_one() -> None:
    first = token_id_of(mint(token_id=None))
    second = token_id_of(mint(token_id=None))
    assert first != second and len(first) == 16
