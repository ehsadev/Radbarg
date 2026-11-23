"""Opt-in PostgreSQL checks for durable admin transactions and audit immutability."""

import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from administration import (
    AdminAction,
    AdministrationService,
    AdminPrincipal,
    SupportStatus,
)
from administration.postgres import PostgresAdministrationStore
from entitlements import GrantKind, QuotaLimits, create_grant
from identity.postgres import PostgresIdentityStore

DATABASE_URL = os.environ.get("RADBARG_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set RADBARG_TEST_DATABASE_URL to a disposable PostgreSQL database migrated through 0009",
)


def test_admin_grant_revoke_and_audit_commit_together() -> None:
    assert DATABASE_URL is not None
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    accounts = PostgresIdentityStore(engine)
    now = datetime.now(UTC)
    actor_id = accounts.find_or_create_external_account(
        "admin-test", str(uuid4()), None, False, now
    ).id
    recipient_id = accounts.find_or_create_external_account(
        "admin-test", str(uuid4()), None, False, now
    ).id
    principal = AdminPrincipal(
        actor_id,
        frozenset(
            {
                AdminAction.ISSUE_GRANT,
                AdminAction.REVOKE_GRANT,
                AdminAction.SET_SUPPORT_STATUS,
            }
        ),
    )
    service = AdministrationService(PostgresAdministrationStore(engine))
    grant = create_grant(
        kind=GrantKind.GIFT,
        issuer_id=str(actor_id),
        recipient_id=str(recipient_id),
        reason="integration coverage",
        starts_at=now,
        expires_at=now + timedelta(days=3),
        limits=QuotaLimits({"pages": 25}),
        issuer_is_admin=True,
    )
    try:
        grant_id = service.issue_grant(principal, grant, at=now)
        revoked = service.revoke_grant(principal, grant_id, at=now + timedelta(hours=1))
        assert revoked.revoked_at == now + timedelta(hours=1)
        service.set_support_status(
            principal, recipient_id, SupportStatus.REVIEW, at=now + timedelta(hours=2)
        )
        with Session(engine) as session:
            stored = (
                session.execute(
                    text(
                        "SELECT kind, limits, revoked_at FROM access_grants WHERE id=:id"
                    ),
                    {"id": grant_id},
                )
                .mappings()
                .one()
            )
            assert stored["kind"] == "gift"
            assert stored["limits"] == {"pages": 25}
            assert stored["revoked_at"] == now + timedelta(hours=1)
            audit = (
                session.execute(
                    text(
                        "SELECT action, metadata FROM admin_audit_events WHERE actor_id=:actor ORDER BY id"
                    ),
                    {"actor": actor_id},
                )
                .mappings()
                .all()
            )
            assert [row["action"] for row in audit] == [
                "grant.issue",
                "grant.revoke",
                "support.status.set",
            ]
            assert audit[0]["metadata"]["grant_id"] == str(grant_id)
            assert (
                session.scalar(
                    text("SELECT support_status FROM users WHERE id=:id"),
                    {"id": recipient_id},
                )
                == "review"
            )

        # The migration enforces append-only behavior even for direct SQL writers.
        with pytest.raises(DBAPIError):
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "UPDATE admin_audit_events SET target_id='tampered' WHERE actor_id=:actor"
                    ),
                    {"actor": actor_id},
                )
    finally:
        # Audit rows are intentionally immutable; these accounts remain in the disposable DB.
        with Session(engine) as session, session.begin():
            session.execute(
                text("DELETE FROM access_grants WHERE recipient_id=:id"),
                {"id": recipient_id},
            )
        engine.dispose()
