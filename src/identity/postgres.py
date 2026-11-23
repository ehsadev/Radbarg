"""PostgreSQL persistence for identity records and opaque credentials."""

from datetime import datetime
from typing import Protocol
from uuid import UUID, uuid4

from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from identity.oidc import OidcChallenge
from identity.service import (
    Account,
    ExternalIdentity,
    IdentityConflict,
    SignInChallenge,
)
from identity.service import (
    Session as IdentitySession,
)


class OidcLoginChallenge(Protocol):
    """Minimal state/nonce persistence port for an OIDC callback adapter."""

    def add_oidc_challenge(self, challenge: OidcChallenge) -> None: ...

    def consume_oidc_challenge(
        self, state_digest: str, browser_digest: str, now: datetime
    ) -> OidcChallenge | None: ...


class PostgresIdentityStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def find_or_create_email_account(self, email: str, now: datetime) -> Account:
        return self._find_or_create_account("email", email, email, True, now)

    def find_or_create_external_account(
        self,
        provider: str,
        subject: str,
        email: str | None,
        email_verified: bool,
        now: datetime,
    ) -> Account:
        return self._find_or_create_account(
            provider, subject, email, email_verified, now
        )

    def _find_or_create_account(
        self,
        provider: str,
        subject: str,
        email: str | None,
        email_verified: bool,
        now: datetime,
    ) -> Account:
        candidate_id = uuid4()
        with Session(self._engine) as session, session.begin():
            created_at = session.execute(
                text(
                    """INSERT INTO users (id, identity_subject, created_at)
                    VALUES (:id, :subject, :created_at)
                    ON CONFLICT (id) DO NOTHING RETURNING created_at"""
                ),
                {
                    "id": candidate_id,
                    "subject": f"account:{candidate_id}",
                    "created_at": now,
                },
            ).scalar_one_or_none()
            if created_at is None:
                raise RuntimeError("could not allocate a unique account ID")
            inserted = session.execute(
                text(
                    """INSERT INTO external_identities
                    (account_id, provider, subject, email, email_verified)
                    VALUES (:account_id, :provider, :subject, :email, :email_verified)
                    ON CONFLICT (provider, subject) DO NOTHING RETURNING account_id"""
                ),
                {
                    "account_id": candidate_id,
                    "provider": provider,
                    "subject": subject,
                    "email": email,
                    "email_verified": email_verified,
                },
            ).scalar_one_or_none()
            if inserted is not None:
                return Account(candidate_id, created_at)
            session.execute(
                text("DELETE FROM users WHERE id = :id"), {"id": candidate_id}
            )
            winner = session.execute(
                text(
                    "SELECT u.id, u.created_at FROM users AS u JOIN external_identities AS i "
                    "ON i.account_id = u.id WHERE i.provider = :provider AND i.subject = :subject"
                ),
                {"provider": provider, "subject": subject},
            ).one_or_none()
            if winner is None:
                raise RuntimeError("conflicting identity was not found")
            return Account(winner[0], winner[1])

    def find_external_identity(
        self, provider: str, subject: str
    ) -> ExternalIdentity | None:
        with Session(self._engine) as session:
            row = (
                session.execute(
                    text(
                        "SELECT account_id, provider, subject, email, email_verified "
                        "FROM external_identities WHERE provider = :provider AND subject = :subject"
                    ),
                    {"provider": provider, "subject": subject},
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            return None
        return ExternalIdentity(
            row["account_id"],
            row["provider"],
            row["subject"],
            row["email"],
            row["email_verified"],
        )

    def add_external_identity(self, identity: ExternalIdentity) -> None:
        with Session(self._engine) as session, session.begin():
            inserted = session.execute(
                text(
                    """INSERT INTO external_identities
                    (account_id, provider, subject, email, email_verified)
                    VALUES (:account_id, :provider, :subject, :email, :email_verified)
                    ON CONFLICT (provider, subject) DO NOTHING RETURNING account_id"""
                ),
                {
                    "account_id": identity.account_id,
                    "provider": identity.provider,
                    "subject": identity.subject,
                    "email": identity.email,
                    "email_verified": identity.email_verified,
                },
            ).scalar_one_or_none()
            if inserted is None:
                owner = session.execute(
                    text(
                        "SELECT account_id FROM external_identities WHERE provider=:provider AND subject=:subject"
                    ),
                    {"provider": identity.provider, "subject": identity.subject},
                ).scalar_one_or_none()
                if owner != identity.account_id:
                    raise IdentityConflict("identity belongs to another account")

    def add_challenge(self, challenge: SignInChallenge) -> None:
        with Session(self._engine) as session, session.begin():
            session.execute(
                text(
                    """INSERT INTO identity_challenges
                    (token_digest, email, purpose, account_id, expires_at, consumed_at)
                    VALUES (:token_digest, :email, :purpose, :account_id, :expires_at, :consumed_at)"""
                ),
                {
                    "token_digest": challenge.token_digest,
                    "email": challenge.email,
                    "purpose": challenge.purpose,
                    "account_id": challenge.account_id,
                    "expires_at": challenge.expires_at,
                    "consumed_at": challenge.consumed_at,
                },
            )

    def consume_challenge(
        self,
        token_digest: str,
        now: datetime,
        purpose: str,
        account_id: UUID | None,
    ) -> SignInChallenge | None:
        with Session(self._engine) as session, session.begin():
            row = (
                session.execute(
                    text(
                        """UPDATE identity_challenges SET consumed_at = :now
                    WHERE token_digest = :token_digest AND expires_at > :now
                      AND consumed_at IS NULL AND purpose = :purpose
                      AND account_id IS NOT DISTINCT FROM :account_id
                    RETURNING token_digest, email, expires_at, purpose, account_id, consumed_at"""
                    ),
                    {
                        "token_digest": token_digest,
                        "now": now,
                        "purpose": purpose,
                        "account_id": account_id,
                    },
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            return None
        return SignInChallenge(
            row["token_digest"],
            row["email"],
            row["expires_at"],
            row["purpose"],
            row["account_id"],
            row["consumed_at"],
        )

    def bind_verified_email(self, account_id: UUID, email: str) -> None:
        with Session(self._engine) as session, session.begin():
            inserted = session.execute(
                text(
                    """INSERT INTO external_identities
                    (account_id, provider, subject, email, email_verified)
                    VALUES (:account_id, 'email', :email, :email, TRUE)
                    ON CONFLICT (provider, subject) DO NOTHING RETURNING account_id"""
                ),
                {"account_id": account_id, "email": email},
            ).scalar_one_or_none()
            if inserted is None:
                owner = session.execute(
                    text(
                        "SELECT account_id FROM external_identities WHERE provider='email' AND subject=:email"
                    ),
                    {"email": email},
                ).scalar_one_or_none()
                if owner != account_id:
                    raise IdentityConflict("email is already bound to another account")

    def add_session(self, identity_session: IdentitySession) -> None:
        with Session(self._engine) as session, session.begin():
            session.execute(
                text(
                    """INSERT INTO identity_sessions
                    (token_digest, account_id, expires_at, revoked_at)
                    VALUES (:token_digest, :account_id, :expires_at, :revoked_at)"""
                ),
                {
                    "token_digest": identity_session.token_digest,
                    "account_id": identity_session.account_id,
                    "expires_at": identity_session.expires_at,
                    "revoked_at": identity_session.revoked_at,
                },
            )

    def get_session(self, token_digest: str) -> IdentitySession | None:
        with Session(self._engine) as session:
            row = (
                session.execute(
                    text(
                        "SELECT token_digest, account_id, expires_at, revoked_at "
                        "FROM identity_sessions WHERE token_digest = :digest"
                    ),
                    {"digest": token_digest},
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            return None
        return IdentitySession(
            row["token_digest"], row["account_id"], row["expires_at"], row["revoked_at"]
        )

    def revoke_session(self, token_digest: str, now: datetime) -> bool:
        with Session(self._engine) as session, session.begin():
            result = session.execute(
                text(
                    """UPDATE identity_sessions SET revoked_at = :now
                    WHERE token_digest = :digest AND revoked_at IS NULL"""
                    " RETURNING token_digest"
                ),
                {"digest": token_digest, "now": now},
            ).scalar_one_or_none()
            return result is not None

    def add_oidc_challenge(self, challenge: OidcChallenge) -> None:
        with Session(self._engine) as session, session.begin():
            session.execute(
                text(
                    """INSERT INTO oidc_login_challenges
                    (state_digest, browser_digest, nonce, code_verifier, expires_at)
                    VALUES (:state_digest, :browser_digest, :nonce, :code_verifier, :expires_at)"""
                ),
                {
                    "state_digest": challenge.state_digest,
                    "browser_digest": challenge.browser_digest,
                    "nonce": challenge.nonce,
                    "code_verifier": challenge.code_verifier,
                    "expires_at": challenge.expires_at,
                },
            )

    def consume_oidc_challenge(
        self, state_digest: str, browser_digest: str, now: datetime
    ) -> OidcChallenge | None:
        with Session(self._engine) as session, session.begin():
            row = (
                session.execute(
                    text(
                        """UPDATE oidc_login_challenges SET consumed_at = :now
                        WHERE state_digest = :state_digest AND browser_digest = :browser_digest
                          AND expires_at > :now AND consumed_at IS NULL
                        RETURNING state_digest, browser_digest, nonce, code_verifier, expires_at"""
                    ),
                    {
                        "state_digest": state_digest,
                        "browser_digest": browser_digest,
                        "now": now,
                    },
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            return None
        return OidcChallenge(
            row["state_digest"],
            row["browser_digest"],
            row["nonce"],
            row["code_verifier"],
            row["expires_at"],
        )
