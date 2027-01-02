"""Short-lived, revocable, project-scoped capture tokens (umbrella #328 §1; issue #749).

The capture server has never had an authentication layer: the extension posts to a local backend and the
request is trusted because of where it came from. A *remote* researcher's browser needs more than that —
the backend is reachable over HTTPS, so every request must say who is asking, for which project and
dataset, and in which session, and the server must be able to refuse all three.

This module is that statement and that refusal, with no HTTP, no storage and no clock of its own:

* **The token is scoped, not a password.** It names the researcher, the project, the dataset and the
  session it may touch, and it expires. It carries no cookie, no platform credential and no study data.
* **Expiry is short.** Fifteen minutes by default, one hour maximum. A stolen token is a fifteen-minute
  problem, and revocation (``jti``) is a set the caller owns, not a database this module invents.
* **The signature is checked before the claims are read.** The payload is attacker-controlled input until
  the HMAC verifies, so nothing parses it into a decision first.
* **Membership is a second gate.** A valid token for a project the researcher is not a member of is still
  refused: the token says what was asked for, the membership map says what is allowed.
* **Nothing secret is printable.** ``AccessGrant`` holds no token, and ``TokenError`` / ``AccessDenied``
  messages never quote the token, so an exception cannot leak a live credential into a log.

Format: ``de1.<base64url(payload)>.<base64url(hmac-sha256(payload))>``. The prefix is the version, so a
future format can be refused rather than guessed at.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from collections.abc import Iterable, Mapping

#: Version prefix. A token that does not start with it is refused, not parsed.
TOKEN_VERSION = "de1"

#: Short by design: a pairing lasts for a session of browsing, not for a research project.
DEFAULT_TTL_SECONDS = 900
MAX_TTL_SECONDS = 3600

#: Clock skew tolerated on the ``iat`` claim only. Expiry is not given slack: a token is short precisely
#: so that the expiry check can be strict.
MAX_CLOCK_SKEW_SECONDS = 60


class TokenError(ValueError):
    """The token is not one of ours: wrong shape, wrong signature, unreadable claims."""


class AccessDenied(PermissionError):
    """The token is ours but does not authorise this request."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    try:
        return base64.urlsafe_b64decode(text + padding)
    except (binascii.Error, ValueError) as exc:  # pragma: no cover - defensive, exercised via shape tests
        raise TokenError("token is not valid base64url") from exc


def _signature(secret: bytes, payload: str) -> str:
    return _b64encode(hmac.new(secret, payload.encode("ascii"), hashlib.sha256).digest())


@dataclass(frozen=True)
class AccessGrant:
    """What a verified token authorises. Deliberately does not carry the token itself."""

    researcher: str
    project: str
    dataset: str
    session_id: str
    issued_at: datetime
    expires_at: datetime

    def is_expired(self, *, now: datetime | None = None) -> bool:
        return (now or _now()) >= self.expires_at

    def expire(self) -> "AccessGrant":
        """The same scope with an expiry in the past — used when a caller must continue after the TTL."""
        return AccessGrant(
            researcher=self.researcher,
            project=self.project,
            dataset=self.dataset,
            session_id=self.session_id,
            issued_at=self.issued_at,
            expires_at=self.issued_at - timedelta(seconds=1),
        )

    def require_scope(self, *, project: str, dataset: str, session_id: str) -> None:
        """Every request names its scope; a token for another project, dataset or session is refused."""
        if (project, dataset) != (self.project, self.dataset):
            raise AccessDenied(
                f"token is scoped to {self.project}/{self.dataset}, not {project}/{dataset}"
            )
        if session_id != self.session_id:
            raise AccessDenied("token is scoped to a different session")

    def __repr__(self) -> str:  # no token, and no researcher identity in a traceback either
        return (
            f"AccessGrant(project={self.project!r}, dataset={self.dataset!r}, "
            f"session_id={self.session_id!r}, expires_at={self.expires_at.isoformat()})"
        )


def mint_token(
    *,
    secret: str | bytes,
    researcher: str,
    project: str,
    dataset: str,
    session_id: str,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
    now: datetime | None = None,
    token_id: str | None = None,
) -> str:
    """Mint a scoped token. ``token_id`` is the revocation handle; ``secrets`` supplies it by default."""
    key = secret.encode("utf-8") if isinstance(secret, str) else secret
    if not key:
        raise TokenError("a signing secret is required; an empty secret signs nothing")
    if not 0 < ttl_seconds <= MAX_TTL_SECONDS:
        raise TokenError(f"ttl_seconds must be between 1 and {MAX_TTL_SECONDS}")
    for name, value in (("researcher", researcher), ("project", project),
                        ("dataset", dataset), ("session_id", session_id)):
        if not value or not str(value).strip():
            raise TokenError(f"{name} is required in a capture token")
    issued = now or _now()
    claims = {
        "sub": researcher,
        "prj": project,
        "dts": dataset,
        "ses": session_id,
        "iat": int(issued.timestamp()),
        "exp": int((issued + timedelta(seconds=ttl_seconds)).timestamp()),
        "jti": token_id or secrets.token_hex(8),
    }
    payload = _b64encode(json.dumps(claims, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    return f"{TOKEN_VERSION}.{payload}.{_signature(key, payload)}"


def verify_token(
    token: str,
    *,
    secret: str | bytes,
    now: datetime | None = None,
    revoked: Iterable[str] = (),
    memberships: Mapping[str, Iterable[str]] | None = None,
) -> AccessGrant:
    """Verify a token and return its grant, or refuse it.

    ``revoked`` is a set of ``jti`` values the caller maintains; ``memberships`` maps a project to the
    researchers allowed in it. Both are optional so a caller can separate authentication from
    authorisation, but a request that skips ``memberships`` has not checked membership at all.
    """
    key = secret.encode("utf-8") if isinstance(secret, str) else secret
    parts = token.split(".") if isinstance(token, str) else []
    if len(parts) != 3 or parts[0] != TOKEN_VERSION:
        raise TokenError("not a capture token")
    _, payload, signature = parts
    # Signature first: the payload is untrusted input until this passes.
    if not hmac.compare_digest(signature, _signature(key, payload)):
        raise TokenError("token signature does not verify")
    try:
        claims = json.loads(_b64decode(payload))
    except (TokenError, ValueError) as exc:
        raise TokenError("token claims are not readable") from exc
    if not isinstance(claims, dict):
        raise TokenError("token claims are not an object")

    def claim(name: str) -> Any:
        if name not in claims:
            raise TokenError(f"token is missing the {name!r} claim")
        return claims[name]

    try:
        issued = datetime.fromtimestamp(int(claim("iat")), tz=timezone.utc)
        expires = datetime.fromtimestamp(int(claim("exp")), tz=timezone.utc)
    except (TypeError, ValueError, OSError) as exc:
        raise TokenError("token timestamps are not valid") from exc

    moment = now or _now()
    if expires <= moment:
        raise AccessDenied("token has expired; pair the browser again")
    if issued > moment + timedelta(seconds=MAX_CLOCK_SKEW_SECONDS):
        raise AccessDenied("token was issued in the future; check the clock")

    token_id = claim("jti")
    if token_id in set(revoked):
        raise AccessDenied("token has been revoked")

    researcher, project, dataset, session_id = (
        str(claim("sub")), str(claim("prj")), str(claim("dts")), str(claim("ses"))
    )
    if memberships is not None:
        allowed = memberships.get(project) or ()
        if researcher not in set(allowed):
            raise AccessDenied(f"{researcher!r} is not a member of project {project!r}")

    return AccessGrant(
        researcher=researcher,
        project=project,
        dataset=dataset,
        session_id=session_id,
        issued_at=issued,
        expires_at=expires,
    )


def token_id_of(token: str) -> str:
    """Read the revocation handle out of a token the caller already verified.

    Kept separate so revocation can be recorded from the grant path without re-verifying; it refuses a
    malformed token rather than returning a plausible-looking empty handle.
    """
    parts = token.split(".") if isinstance(token, str) else []
    if len(parts) != 3 or parts[0] != TOKEN_VERSION:
        raise TokenError("not a capture token")
    try:
        claims = json.loads(_b64decode(parts[1]))
    except (TokenError, ValueError) as exc:
        raise TokenError("token claims are not readable") from exc
    token_id = claims.get("jti") if isinstance(claims, dict) else None
    if not token_id:
        raise TokenError("token has no revocation handle")
    return str(token_id)
