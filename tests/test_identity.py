from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from identity.service import (
    Account,
    ExternalIdentity,
    IdentityConflict,
    IdentityService,
    InvalidCredential,
    Session,
    SignInChallenge,
)


class MemoryIdentityStore:
    def __init__(self) -> None:
        self.accounts: dict[UUID, Account] = {}
        self.identities: dict[tuple[str, str], ExternalIdentity] = {}
        self.challenges: dict[str, SignInChallenge] = {}
        self.sessions: dict[str, Session] = {}

    def create_account(self, account: Account) -> None:
        self.accounts[account.id] = account

    def find_account_by_verified_email(self, email: str) -> Account | None:
        identity = self.identities.get(("email", email))
        return self.accounts.get(identity.account_id) if identity else None

    def find_or_create_email_account(self, email: str, now: datetime) -> Account:
        account = self.find_account_by_verified_email(email)
        if account is not None:
            return account
        account = Account(UUID(int=len(self.accounts) + 1), now)
        self.create_account(account)
        self.add_external_identity(
            ExternalIdentity(account.id, "email", email, email, True)
        )
        return account

    def find_external_identity(
        self, provider: str, subject: str
    ) -> ExternalIdentity | None:
        return self.identities.get((provider, subject))

    def add_external_identity(self, identity: ExternalIdentity) -> None:
        key = (identity.provider, identity.subject)
        if key in self.identities:
            raise IdentityConflict("identity already linked")
        self.identities[key] = identity

    def find_or_create_external_account(
        self,
        provider: str,
        subject: str,
        email: str | None,
        email_verified: bool,
        now: datetime,
    ) -> Account:
        identity = self.find_external_identity(provider, subject)
        if identity is not None:
            return self.accounts[identity.account_id]
        account = Account(UUID(int=len(self.accounts) + 1), now)
        self.create_account(account)
        self.add_external_identity(
            ExternalIdentity(account.id, provider, subject, email, email_verified)
        )
        return account

    def add_challenge(self, challenge: SignInChallenge) -> None:
        self.challenges[challenge.token_digest] = challenge

    def consume_challenge(
        self,
        token_digest: str,
        now: datetime,
        purpose: str,
        account_id: UUID | None,
    ) -> SignInChallenge | None:
        challenge = self.challenges.get(token_digest)
        if (
            challenge is None
            or challenge.consumed_at is not None
            or challenge.expires_at <= now
            or challenge.purpose != purpose
            or challenge.account_id != account_id
        ):
            return None
        self.challenges[token_digest] = SignInChallenge(
            challenge.token_digest,
            challenge.email,
            challenge.expires_at,
            challenge.purpose,
            challenge.account_id,
            now,
        )
        return challenge

    def bind_verified_email(self, account_id: UUID, email: str) -> None:
        existing = self.find_external_identity("email", email)
        if existing is not None and existing.account_id != account_id:
            raise IdentityConflict("email is already bound to another account")
        if existing is None:
            self.add_external_identity(
                ExternalIdentity(account_id, "email", email, email, True)
            )

    def add_session(self, session: Session) -> None:
        self.sessions[session.token_digest] = session

    def get_session(self, token_digest: str) -> Session | None:
        return self.sessions.get(token_digest)

    def revoke_session(self, token_digest: str, now: datetime) -> bool:
        session = self.sessions.get(token_digest)
        if session is None or session.revoked_at is not None:
            return False
        self.sessions[token_digest] = Session(
            session.token_digest, session.account_id, session.expires_at, now
        )
        return True


def test_email_challenge_creates_stable_verified_account_once() -> None:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    store = MemoryIdentityStore()
    service = IdentityService(store)
    first = service.issue_email_challenge(" User@Example.COM ", now)
    account_id = service.complete_email_sign_in(first, now + timedelta(seconds=1))
    second = service.issue_email_challenge("User@example.com", now)

    assert (
        service.complete_email_sign_in(second, now + timedelta(seconds=1)) == account_id
    )
    assert len(store.accounts) == 1
    assert store.find_external_identity(
        "email", "User@example.com"
    ) == ExternalIdentity(
        account_id, "email", "User@example.com", "User@example.com", True
    )


def test_email_challenge_is_single_use_and_expires() -> None:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    store = MemoryIdentityStore()
    service = IdentityService(store)
    token = service.issue_email_challenge("user@example.com", now, ttl_seconds=5)
    service.complete_email_sign_in(token, now + timedelta(seconds=1))
    with pytest.raises(InvalidCredential):
        service.complete_email_sign_in(token, now + timedelta(seconds=2))

    expired = service.issue_email_challenge("other@example.com", now, ttl_seconds=5)
    with pytest.raises(InvalidCredential):
        service.complete_email_sign_in(expired, now + timedelta(seconds=5))


def test_google_verified_email_does_not_attach_to_existing_email_account() -> None:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    store = MemoryIdentityStore()
    service = IdentityService(store)
    email_account = service.complete_email_sign_in(
        service.issue_email_challenge("user@example.com", now),
        now + timedelta(seconds=1),
    )
    google_account = service.sign_in_external(
        "google", "stable-subject", now, email="user@example.com", email_verified=True
    )
    assert google_account != email_account


def test_linking_requires_verified_email_and_rejects_other_account() -> None:
    store = MemoryIdentityStore()
    service = IdentityService(store)
    account_a, account_b = UUID(int=1), UUID(int=2)
    with pytest.raises(IdentityConflict):
        service.link_verified_identity(
            account_a, "google", "sub-1", email="a@example.com"
        )
    identity = service.link_verified_identity(
        account_a, "google", "sub-1", email="A@example.com", email_verified=True
    )
    assert identity.email == "A@example.com"
    assert service.link_verified_identity(account_a, "google", "sub-1") == identity
    with pytest.raises(IdentityConflict):
        service.link_verified_identity(account_b, "google", "sub-1")
    with pytest.raises(IdentityConflict):
        service.link_verified_identity(
            account_a,
            "email",
            "a@example.com",
            email="a@example.com",
            email_verified=True,
        )


def test_session_token_is_opaque_expires_and_can_be_revoked() -> None:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    store = MemoryIdentityStore()
    service = IdentityService(store)
    account_id = UUID(int=3)
    token = service.create_session(account_id, now, ttl_seconds=10)

    assert token not in {session.token_digest for session in store.sessions.values()}
    assert service.resolve_session(token, now + timedelta(seconds=1)) == account_id
    assert service.resolve_session(token, now + timedelta(seconds=10)) is None
    assert service.revoke_session(token, now + timedelta(seconds=2))
    assert service.resolve_session(token, now + timedelta(seconds=3)) is None


def test_account_bound_email_link_rejects_wrong_account_and_purpose_then_replay() -> (
    None
):
    now = datetime(2026, 1, 1, tzinfo=UTC)
    store = MemoryIdentityStore()
    service = IdentityService(store)
    account_a, account_b = UUID(int=10), UUID(int=11)
    link_token = service.issue_email_link_challenge(account_a, "new@example.com", now)

    with pytest.raises(InvalidCredential):
        service.complete_email_link(link_token, account_b, now + timedelta(seconds=1))
    service.complete_email_link(link_token, account_a, now + timedelta(seconds=2))
    assert store.find_external_identity("email", "new@example.com") == ExternalIdentity(
        account_a, "email", "new@example.com", "new@example.com", True
    )
    with pytest.raises(InvalidCredential):
        service.complete_email_link(link_token, account_a, now + timedelta(seconds=3))

    sign_in_token = service.issue_email_challenge("other@example.com", now)
    with pytest.raises(InvalidCredential):
        service.complete_email_link(
            sign_in_token, account_a, now + timedelta(seconds=1)
        )
    assert service.complete_email_sign_in(sign_in_token, now + timedelta(seconds=2))


def test_email_link_cannot_take_identity_from_another_account() -> None:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    store = MemoryIdentityStore()
    service = IdentityService(store)
    owner = service.complete_email_sign_in(
        service.issue_email_challenge("claimed@example.com", now),
        now + timedelta(seconds=1),
    )
    other = UUID(int=99)
    token = service.issue_email_link_challenge(other, "claimed@example.com", now)
    with pytest.raises(IdentityConflict):
        service.complete_email_link(token, other, now + timedelta(seconds=1))
    assert store.find_external_identity(
        "email", "claimed@example.com"
    ) == ExternalIdentity(
        owner, "email", "claimed@example.com", "claimed@example.com", True
    )


def test_email_normalization_rejects_control_characters_and_multiple_at_signs() -> None:
    from identity.service import normalize_email

    with pytest.raises(ValueError):
        normalize_email("user\n@example.com")
    with pytest.raises(ValueError):
        normalize_email("user@@example.com")
