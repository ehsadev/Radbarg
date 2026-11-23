"""Opt-in PostgreSQL checks for identity transaction guarantees."""

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from threading import Barrier
from unittest.mock import create_autospec
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, delete, text
from sqlalchemy.orm import Session

from api.app import create_app
from conversations.service import ConversationAnswerer
from documents.adapters.models import ConversationRow, UserRow
from documents.adapters.owners import PostgresOwnerRegistry
from identity.oidc import (
    OidcChallengeFlow,
    ValidatedOidcClaims,
)
from identity.postgres import PostgresIdentityStore
from identity.service import (
    IdentityConflict,
    IdentityService,
    InvalidCredential,
    SignInChallenge,
)

DATABASE_URL = os.environ.get("RADBARG_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set RADBARG_TEST_DATABASE_URL to a disposable migrated PostgreSQL database",
)


def _cleanup(engine: Engine, account_ids: set[UUID], challenge_ids: set[str]) -> None:
    with Session(engine) as session, session.begin():
        session.execute(
            text("DELETE FROM identity_sessions WHERE account_id = ANY(:ids)"),
            {"ids": list(account_ids)},
        )
        session.execute(
            text("DELETE FROM identity_challenges WHERE token_digest = ANY(:ids)"),
            {"ids": list(challenge_ids)},
        )
        session.execute(
            text("DELETE FROM oidc_login_challenges WHERE state_digest = ANY(:ids)"),
            {"ids": list(challenge_ids)},
        )
        session.execute(delete(UserRow).where(UserRow.id.in_(account_ids)))


def test_account_api_enforces_persisted_session_ownership(tmp_path: Path) -> None:
    assert DATABASE_URL is not None
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    service = IdentityService(PostgresIdentityStore(engine))
    now = datetime.now(UTC)
    owner = service.sign_in_external("test-provider", uuid4().hex, now)
    other = service.sign_in_external("test-provider", uuid4().hex, now)
    try:
        owner_token = service.create_session(owner, now)
        other_token = service.create_session(other, now)
        owner_header = {"Authorization": f"Bearer {owner_token}"}
        other_header = {"Authorization": f"Bearer {other_token}"}
        app = create_app(
            None,
            engine,
            file_root=str(tmp_path),
            conversation_answerer=create_autospec(ConversationAnswerer, instance=True),
            sessions=service,
        )
        with TestClient(app) as client:
            created = client.post("/conversations", headers=owner_header, json={})
            assert created.status_code == 201
            messages = f"/conversations/{created.json()['id']}/messages"
            assert client.get(messages, headers=owner_header).status_code == 200
            assert client.get(messages, headers=other_header).status_code == 404
            assert service.revoke_session(owner_token, datetime.now(UTC))
            assert client.get(messages, headers=owner_header).status_code == 401
    finally:
        with engine.begin() as connection:
            connection.execute(
                delete(ConversationRow).where(
                    ConversationRow.owner_id.in_({owner, other})
                )
            )
        _cleanup(engine, {owner, other}, set())
        engine.dispose()


def test_concurrent_external_sign_in_uses_one_account_and_keeps_local_owner() -> None:
    assert DATABASE_URL is not None
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    store = PostgresIdentityStore(engine)
    now = datetime.now(UTC)
    barrier = Barrier(2)
    local_owner = uuid4()
    PostgresOwnerRegistry(engine).ensure_local_owner(local_owner)

    def sign_in(_: int) -> UUID:
        barrier.wait(timeout=10)
        return store.find_or_create_external_account(
            "test-provider", f"subject-{local_owner}", "same@example.test", True, now
        ).id

    account_ids: set[UUID] = set()
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            account_ids = set(pool.map(sign_in, range(2)))
        assert len(account_ids) == 1
        identity = store.find_external_identity(
            "test-provider", f"subject-{local_owner}"
        )
        assert identity is not None and identity.account_id in account_ids
        persisted_account = store.find_or_create_external_account(
            "test-provider",
            f"subject-{local_owner}",
            "same@example.test",
            True,
            now + timedelta(hours=1),
        )
        assert persisted_account.id in account_ids
        assert persisted_account.created_at == now
        with Session(engine) as session:
            local_subject = session.scalar(
                text("SELECT identity_subject FROM users WHERE id=:id"),
                {"id": local_owner},
            )
            orphan_candidates = session.scalar(
                text(
                    """SELECT count(*) FROM users AS u
                    WHERE u.identity_subject LIKE 'account:%'
                      AND NOT EXISTS (
                        SELECT 1 FROM external_identities AS i WHERE i.account_id = u.id
                      )"""
                )
            )
        assert local_subject == f"local:{local_owner}"
        assert orphan_candidates == 0
    finally:
        _cleanup(engine, account_ids | {local_owner}, set())
        engine.dispose()


def test_challenge_consume_is_atomic_and_email_binding_is_unique() -> None:
    assert DATABASE_URL is not None
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    store = PostgresIdentityStore(engine)
    now = datetime.now(UTC)
    account_a = store.find_or_create_external_account(
        "test-provider", f"a-{uuid4()}", None, False, now
    ).id
    account_b = store.find_or_create_external_account(
        "test-provider", f"b-{uuid4()}", None, False, now
    ).id
    digest = f"{uuid4().hex}{uuid4().hex}"
    challenge = SignInChallenge(
        digest,
        f"bound-{uuid4()}@example.test",
        now + timedelta(minutes=5),
        "link_email",
        account_a,
    )
    try:
        store.add_challenge(challenge)
        assert store.consume_challenge(digest, now, "link_email", account_b) is None
        assert store.consume_challenge(digest, now, "sign_in", None) is None
        consumed = store.consume_challenge(digest, now, "link_email", account_a)
        assert consumed is not None and consumed.account_id == account_a
        assert store.consume_challenge(digest, now, "link_email", account_a) is None

        store.bind_verified_email(account_a, challenge.email)
        with pytest.raises(IdentityConflict):
            store.bind_verified_email(account_b, challenge.email)
    finally:
        _cleanup(engine, {account_a, account_b}, {digest})
        engine.dispose()


def test_session_revocation_and_oidc_flow_is_browser_bound_expiring_and_single_use() -> (
    None
):
    assert DATABASE_URL is not None
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    store = PostgresIdentityStore(engine)
    account_id = store.find_or_create_external_account(
        "test-provider", f"session-{uuid4()}", None, False, datetime.now(UTC)
    ).id
    service = IdentityService(store)
    now = datetime.now(UTC)
    token = service.create_session(account_id, now)
    flow = OidcChallengeFlow(store)
    browser = f"browser-{uuid4()}"
    authorization = flow.begin(browser, now)

    class Exchanger:
        def exchange(self, code: str, code_verifier: str) -> ValidatedOidcClaims:
            assert code == "authorization-code"
            assert len(code_verifier) >= 43
            return ValidatedOidcClaims("oidc-subject", authorization.nonce)

    try:
        assert service.resolve_session(token, now + timedelta(seconds=1)) == account_id
        assert service.revoke_session(token, now + timedelta(seconds=2))
        assert not service.revoke_session(token, now + timedelta(seconds=3))
        assert service.resolve_session(token, now + timedelta(seconds=3)) is None

        with pytest.raises(InvalidCredential):
            flow.complete(
                "authorization-code",
                authorization.state,
                "wrong-browser",
                now,
                Exchanger(),
            )
        claims = flow.complete(
            "authorization-code", authorization.state, browser, now, Exchanger()
        )
        assert claims.subject == "oidc-subject"
        with pytest.raises(InvalidCredential):
            flow.complete(
                "authorization-code", authorization.state, browser, now, Exchanger()
            )

        expiring = flow.begin(browser, now, ttl_seconds=1)
        with pytest.raises(InvalidCredential):
            flow.complete(
                "authorization-code",
                expiring.state,
                browser,
                now + timedelta(seconds=1),
                Exchanger(),
            )
    finally:
        _cleanup(engine, {account_id}, set())
        with Session(engine) as session, session.begin():
            session.execute(
                text(
                    "DELETE FROM oidc_login_challenges WHERE browser_digest = :digest"
                ),
                {"digest": sha256(browser.encode()).hexdigest()},
            )
        engine.dispose()


def test_email_sign_in_does_not_implicitly_link_oidc_account() -> None:
    assert DATABASE_URL is not None
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    store = PostgresIdentityStore(engine)
    service = IdentityService(store)
    now = datetime.now(UTC)
    email = f"same-{uuid4()}@example.test"
    subject = f"subject-{uuid4()}"
    oidc_id = service.sign_in_external(
        "google", subject, now, email=email, email_verified=True
    )
    token = service.issue_email_challenge(email, now)
    from hashlib import sha256

    challenge_digest = sha256(token.encode("utf-8")).hexdigest()
    email_id = service.complete_email_sign_in(token, now + timedelta(seconds=1))
    try:
        assert email_id != oidc_id
        email_identity = store.find_external_identity("email", email)
        google_identity = store.find_external_identity("google", subject)
        assert email_identity is not None and email_identity.account_id == email_id
        assert google_identity is not None and google_identity.account_id == oidc_id
    finally:
        with Session(engine) as session, session.begin():
            session.execute(
                text("DELETE FROM identity_sessions WHERE account_id = ANY(:ids)"),
                {"ids": [email_id, oidc_id]},
            )
            session.execute(
                text("DELETE FROM identity_challenges WHERE token_digest=:digest"),
                {"digest": challenge_digest},
            )
            session.execute(delete(UserRow).where(UserRow.id.in_({email_id, oidc_id})))
        engine.dispose()
