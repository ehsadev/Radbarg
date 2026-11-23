import base64
import hashlib
from datetime import UTC, datetime, timedelta

import pytest

from identity.oidc import (
    OidcChallenge,
    OidcChallengeFlow,
    ValidatedOidcClaims,
)
from identity.service import InvalidCredential


class MemoryOidcStore:
    def __init__(self) -> None:
        self.challenges: dict[str, OidcChallenge] = {}

    def add_oidc_challenge(self, challenge: OidcChallenge) -> None:
        self.challenges[challenge.state_digest] = challenge

    def consume_oidc_challenge(
        self, state_digest: str, browser_digest: str, now: datetime
    ) -> OidcChallenge | None:
        challenge = self.challenges.get(state_digest)
        if (
            challenge is None
            or challenge.browser_digest != browser_digest
            or challenge.expires_at <= now
        ):
            return None
        del self.challenges[state_digest]
        return challenge


class FixedExchanger:
    def __init__(self, claims: ValidatedOidcClaims) -> None:
        self.claims = claims
        self.calls: list[tuple[str, str]] = []

    def exchange(self, code: str, code_verifier: str) -> ValidatedOidcClaims:
        self.calls.append((code, code_verifier))
        return self.claims


def test_oidc_challenge_binds_state_nonce_browser_and_pkce() -> None:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    store = MemoryOidcStore()
    flow = OidcChallengeFlow(store)
    authorization = flow.begin("browser-cookie-secret", now)

    assert authorization.code_challenge_method == "S256"
    stored = store.challenges[hashlib.sha256(authorization.state.encode()).hexdigest()]
    assert authorization.code_challenge == _s256(stored.code_verifier)
    assert authorization.nonce == stored.nonce
    assert stored.browser_digest == hashlib.sha256(b"browser-cookie-secret").hexdigest()


def test_oidc_state_is_single_use_and_requires_same_browser() -> None:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    flow = OidcChallengeFlow(MemoryOidcStore())
    auth = flow.begin("browser-a", now)
    claims = ValidatedOidcClaims("google-subject", auth.nonce, "x@example.com", True)

    with pytest.raises(InvalidCredential):
        flow.complete("code", auth.state, "browser-b", now, FixedExchanger(claims))
    exchanger = FixedExchanger(claims)
    assert flow.complete("code", auth.state, "browser-a", now, exchanger) == claims
    assert exchanger.calls[0][0] == "code"
    assert exchanger.calls[0][1]
    with pytest.raises(InvalidCredential):
        flow.complete("code", auth.state, "browser-a", now, exchanger)


def test_oidc_challenge_expiry_and_nonce_mismatch_are_rejected() -> None:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    flow = OidcChallengeFlow(MemoryOidcStore())
    expired = flow.begin("browser", now, ttl_seconds=5)
    with pytest.raises(InvalidCredential):
        flow.complete(
            "code",
            expired.state,
            "browser",
            now + timedelta(seconds=5),
            FixedExchanger(ValidatedOidcClaims("subject", expired.nonce)),
        )

    mismatch = flow.begin("browser", now)
    with pytest.raises(InvalidCredential, match="nonce"):
        flow.complete(
            "code",
            mismatch.state,
            "browser",
            now,
            FixedExchanger(ValidatedOidcClaims("subject", "wrong-nonce")),
        )


def test_oidc_rejects_empty_subject_and_invalid_lifetime() -> None:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    flow = OidcChallengeFlow(MemoryOidcStore())
    with pytest.raises(ValueError):
        flow.begin("browser", now, ttl_seconds=0)
    auth = flow.begin("browser", now)
    with pytest.raises(InvalidCredential, match="subject"):
        flow.complete(
            "code",
            auth.state,
            "browser",
            now,
            FixedExchanger(ValidatedOidcClaims(" ", auth.nonce)),
        )


def test_oidc_consumes_before_exchange_failure_and_rejects_unicode_input() -> None:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    flow = OidcChallengeFlow(MemoryOidcStore())
    auth = flow.begin("browser", now)

    class FailingExchanger:
        def exchange(self, code: str, code_verifier: str) -> ValidatedOidcClaims:
            raise RuntimeError("provider failure")

    with pytest.raises(RuntimeError, match="provider failure"):
        flow.complete("code", auth.state, "browser", now, FailingExchanger())
    with pytest.raises(InvalidCredential):
        flow.complete("code", auth.state, "browser", now, FailingExchanger())

    with pytest.raises(InvalidCredential):
        flow.complete("code", "状态", "browser", now, FailingExchanger())


def _s256(verifier: str) -> str:
    return (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .rstrip(b"=")
        .decode()
    )
