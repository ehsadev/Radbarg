"""Persistence-neutral identity use cases.

Stores implementing these ports must enforce unique provider/subject and email
identity keys; make each `find_or_create_*` operation atomic; make challenge
consumption atomic; and make identity insertion fail atomically on a uniqueness
conflict. Session revocation and lookup must observe the same persisted record.
The caller of `link_verified_identity` must authenticate the current account and
complete a fresh provider proof for the identity being linked. HTTP and provider
adapters belong at the edges.
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True)
class Account:
    id: UUID
    created_at: datetime


@dataclass(frozen=True)
class ExternalIdentity:
    account_id: UUID
    provider: str
    subject: str
    email: str | None
    email_verified: bool


@dataclass(frozen=True)
class SignInChallenge:
    token_digest: str
    email: str
    expires_at: datetime
    purpose: str = "sign_in"
    account_id: UUID | None = None
    consumed_at: datetime | None = None


@dataclass(frozen=True)
class Session:
    token_digest: str
    account_id: UUID
    expires_at: datetime
    revoked_at: datetime | None = None


class IdentityStore(Protocol):
    def find_or_create_email_account(self, email: str, now: datetime) -> Account:
        """Atomically bind an email identity to exactly one stable account."""
        ...

    def find_external_identity(
        self, provider: str, subject: str
    ) -> ExternalIdentity | None: ...

    def add_external_identity(self, identity: ExternalIdentity) -> None: ...

    def find_or_create_external_account(
        self,
        provider: str,
        subject: str,
        email: str | None,
        email_verified: bool,
        now: datetime,
    ) -> Account:
        """Atomically find/create by provider subject; email never selects an account."""
        ...

    def add_challenge(self, challenge: SignInChallenge) -> None: ...

    def consume_challenge(
        self,
        token_digest: str,
        now: datetime,
        purpose: str,
        account_id: UUID | None,
    ) -> SignInChallenge | None:
        """Atomically consume only if token, expiry, purpose, and account match."""
        ...

    def bind_verified_email(self, account_id: UUID, email: str) -> None:
        """Atomically bind if unused; fail if already bound to another account."""
        ...

    def add_session(self, session: Session) -> None: ...

    def get_session(self, token_digest: str) -> Session | None: ...

    def revoke_session(self, token_digest: str, now: datetime) -> bool: ...


class IdentityConflict(ValueError):
    """An identity is already attached to another account or is invalid."""


class InvalidCredential(ValueError):
    """A challenge or session token is unknown, expired, or already used."""


def normalize_email(email: str) -> str:
    """Normalize email for account lookup; callers must verify ownership first."""
    normalized = email.strip()
    local, separator, domain = normalized.rpartition("@")
    if (
        not separator
        or not local
        or not domain
        or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in normalized)
    ):
        raise ValueError("invalid email address")
    if (
        "@" in local
        or "." not in domain
        or domain.startswith(".")
        or domain.endswith(".")
    ):
        raise ValueError("invalid email address")
    return f"{local}@{domain.casefold()}"


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class IdentityService:
    def __init__(self, store: IdentityStore) -> None:
        self._store = store

    def link_verified_identity(
        self,
        account_id: UUID,
        provider: str,
        subject: str,
        *,
        email: str | None = None,
        email_verified: bool = False,
    ) -> ExternalIdentity:
        """Attach after fresh provider proof; caller must authorize account_id.

        This method does not trust a verified email claim as proof of identity
        ownership and never searches for an account by email.
        """
        if provider == "email":
            raise IdentityConflict(
                "email identities must be linked through an account-bound verification flow"
            )
        if not provider.strip() or not subject.strip():
            raise ValueError("provider and subject are required")
        if email is not None and not email_verified:
            raise IdentityConflict("unverified email cannot be linked")
        normalized = normalize_email(email) if email is not None else None
        existing = self._store.find_external_identity(provider, subject)
        if existing is not None:
            if existing.account_id != account_id:
                raise IdentityConflict("identity belongs to another account")
            return existing
        linked = ExternalIdentity(
            account_id, provider, subject, normalized, email_verified
        )
        self._store.add_external_identity(linked)
        return linked

    def sign_in_external(
        self,
        provider: str,
        subject: str,
        now: datetime,
        *,
        email: str | None = None,
        email_verified: bool = False,
    ) -> UUID:
        """Resolve a provider identity by stable subject, never by email address."""
        if provider == "email" or not provider.strip() or not subject.strip():
            raise ValueError("a non-email provider and subject are required")
        normalized_email = (
            normalize_email(email) if email is not None and email_verified else None
        )
        return self._store.find_or_create_external_account(
            provider, subject, normalized_email, email_verified, now
        ).id

    def issue_email_challenge(
        self, email: str, now: datetime, ttl_seconds: int = 900
    ) -> str:
        if ttl_seconds <= 0:
            raise ValueError("challenge lifetime must be positive")
        token = secrets.token_urlsafe(32)
        self._store.add_challenge(
            SignInChallenge(
                _digest(token),
                normalize_email(email),
                now + timedelta(seconds=ttl_seconds),
                "sign_in",
            )
        )
        return token

    def complete_email_sign_in(self, token: str, now: datetime) -> UUID:
        challenge = self._store.consume_challenge(_digest(token), now, "sign_in", None)
        if challenge is None or challenge.expires_at <= now:
            raise InvalidCredential("invalid or expired sign-in challenge")
        email = normalize_email(challenge.email)
        return self._store.find_or_create_email_account(email, now).id

    def issue_email_link_challenge(
        self, account_id: UUID, email: str, now: datetime, ttl_seconds: int = 900
    ) -> str:
        """Issue proof challenge explicitly bound to the authenticated account."""
        if ttl_seconds <= 0:
            raise ValueError("challenge lifetime must be positive")
        token = secrets.token_urlsafe(32)
        self._store.add_challenge(
            SignInChallenge(
                _digest(token),
                normalize_email(email),
                now + timedelta(seconds=ttl_seconds),
                "link_email",
                account_id,
            )
        )
        return token

    def complete_email_link(
        self, token: str, authenticated_account_id: UUID, now: datetime
    ) -> None:
        """Consume a link proof only for the account that initiated the flow."""
        challenge = self._store.consume_challenge(
            _digest(token), now, "link_email", authenticated_account_id
        )
        if challenge is None or challenge.expires_at <= now:
            raise InvalidCredential("invalid or expired email-link challenge")
        self._store.bind_verified_email(
            authenticated_account_id, normalize_email(challenge.email)
        )

    def create_session(
        self, account_id: UUID, now: datetime, ttl_seconds: int = 86400
    ) -> str:
        if ttl_seconds <= 0:
            raise ValueError("session lifetime must be positive")
        token = secrets.token_urlsafe(32)
        self._store.add_session(
            Session(_digest(token), account_id, now + timedelta(seconds=ttl_seconds))
        )
        return token

    def resolve_session(self, token: str, now: datetime) -> UUID | None:
        session = self._store.get_session(_digest(token))
        if (
            session is None
            or session.revoked_at is not None
            or session.expires_at <= now
        ):
            return None
        return session.account_id

    def revoke_session(self, token: str, now: datetime) -> bool:
        return self._store.revoke_session(_digest(token), now)
