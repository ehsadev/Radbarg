"""Provider-independent OIDC authorization challenge and callback contract.

The adapter must validate issuer, audience, signature, expiry and nonce in the
ID token before constructing ``ValidatedOidcClaims``. This module never parses
or validates ID tokens.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

from identity.service import InvalidCredential


@dataclass(frozen=True)
class OidcChallenge:
    state_digest: str
    browser_digest: str
    nonce: str
    code_verifier: str
    expires_at: datetime


class OidcChallengeStore(Protocol):
    def add_oidc_challenge(self, challenge: OidcChallenge) -> None: ...

    def consume_oidc_challenge(
        self, state_digest: str, browser_digest: str, now: datetime
    ) -> OidcChallenge | None:
        """Atomically consume a live challenge matching this browser binding."""
        ...


class OidcCodeExchanger(Protocol):
    def exchange(self, code: str, code_verifier: str) -> ValidatedOidcClaims:
        """Exchange and validate a code using the verifier; never trust raw claims."""
        ...


@dataclass(frozen=True)
class OidcAuthorization:
    state: str
    nonce: str
    code_challenge: str
    code_challenge_method: str = "S256"


@dataclass(frozen=True)
class ValidatedOidcClaims:
    """Claims delivered only by a trusted OIDC adapter after token validation."""

    subject: str
    nonce: str
    email: str | None = None
    email_verified: bool = False


class OidcChallengeFlow:
    def __init__(self, store: OidcChallengeStore) -> None:
        self._store = store

    def begin(
        self,
        browser_binding: str,
        now: datetime,
        *,
        ttl_seconds: int = 600,
    ) -> OidcAuthorization:
        if not browser_binding or ttl_seconds <= 0:
            raise ValueError("browser binding and positive lifetime are required")
        state = secrets.token_urlsafe(32)
        nonce = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(64)
        challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
        self._store.add_oidc_challenge(
            OidcChallenge(
                _digest(state),
                _digest(browser_binding),
                nonce,
                verifier,
                now + timedelta(seconds=ttl_seconds),
            )
        )
        return OidcAuthorization(state, nonce, challenge)

    def complete(
        self,
        code: str,
        state: str,
        browser_binding: str,
        now: datetime,
        exchanger: OidcCodeExchanger,
    ) -> ValidatedOidcClaims:
        """Consume state, exchange with PKCE, and return nonce-checked claims."""
        if not code or not state or not browser_binding:
            raise InvalidCredential("invalid or expired OIDC challenge")
        challenge = self._store.consume_oidc_challenge(
            _digest(state), _digest(browser_binding), now
        )
        if challenge is None or challenge.expires_at <= now:
            raise InvalidCredential("invalid or expired OIDC challenge")
        claims = exchanger.exchange(code, challenge.code_verifier)
        if not secrets.compare_digest(
            challenge.nonce.encode("utf-8"), claims.nonce.encode("utf-8")
        ):
            raise InvalidCredential("invalid OIDC nonce")
        if not claims.subject.strip():
            raise InvalidCredential("invalid OIDC subject")
        return claims


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _b64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")
