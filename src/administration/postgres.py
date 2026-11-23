"""PostgreSQL transaction adapter for administrative operations."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID, uuid4

from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from administration.service import (
    AccountSummary,
    AdministrationTransaction,
    AuditEvent,
    GrantAuditMetadata,
    SupportAuditMetadata,
    SupportStatus,
)
from entitlements import AccessGrant, GrantKind, QuotaLimits


class PostgresAdministrationStore:
    """Store admin changes and their audit records in one database transaction."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    @contextmanager
    def transaction(self) -> Iterator["_PostgresAdministrationTransaction"]:
        with Session(self._engine) as session, session.begin():
            yield _PostgresAdministrationTransaction(session)


class _PostgresAdministrationTransaction(AdministrationTransaction):
    def __init__(self, session: Session) -> None:
        self._session = session

    def get_account_summary(self, account_id: UUID) -> AccountSummary | None:
        row = (
            self._session.execute(
                text("SELECT id, created_at, support_status FROM users WHERE id=:id"),
                {"id": account_id},
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            return None
        return AccountSummary(
            row["id"], row["created_at"], SupportStatus(row["support_status"])
        )

    def save_grant(self, grant: AccessGrant) -> UUID:
        grant_id = uuid4()
        self._session.execute(
            text("""INSERT INTO access_grants
                (id, kind, issuer_id, recipient_id, reason, starts_at, expires_at, limits, revoked_at)
                VALUES (:id, :kind, :issuer, :recipient, :reason, :starts, :expires,
                    CAST(:limits AS jsonb), :revoked)"""),
            {
                "id": grant_id,
                "kind": grant.kind.value,
                "issuer": UUID(grant.issuer_id),
                "recipient": UUID(grant.recipient_id),
                "reason": grant.reason,
                "starts": grant.starts_at,
                "expires": grant.expires_at,
                "limits": _json(dict(grant.limits.values)),
                "revoked": grant.revoked_at,
            },
        )
        return grant_id

    def get_grant_for_update(self, grant_id: UUID) -> AccessGrant | None:
        row = (
            self._session.execute(
                text("""SELECT kind, issuer_id, recipient_id, reason, starts_at,
                expires_at, limits, revoked_at FROM access_grants WHERE id=:id FOR UPDATE"""),
                {"id": grant_id},
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            return None
        return AccessGrant(
            kind=GrantKind(row["kind"]),
            issuer_id=str(row["issuer_id"]),
            recipient_id=str(row["recipient_id"]),
            reason=row["reason"],
            starts_at=row["starts_at"],
            expires_at=row["expires_at"],
            limits=QuotaLimits(row["limits"]),
            revoked_at=row["revoked_at"],
        )

    def save_revoked_grant(self, grant_id: UUID, grant: AccessGrant) -> None:
        self._session.execute(
            text(
                "UPDATE access_grants SET revoked_at=:revoked WHERE id=:id AND revoked_at IS NULL"
            ),
            {"revoked": grant.revoked_at, "id": grant_id},
        )

    def set_support_status(self, account_id: UUID, status: SupportStatus) -> None:
        self._session.execute(
            text("UPDATE users SET support_status=:status WHERE id=:id"),
            {"status": status.value, "id": account_id},
        )

    def append_audit(self, event: AuditEvent) -> None:
        self._session.execute(
            text("""INSERT INTO admin_audit_events
                (actor_id, target_id, action, occurred_at, metadata)
                VALUES (:actor, :target, :action, :occurred, CAST(:metadata AS jsonb))"""),
            {
                "actor": event.actor_id,
                "target": event.target_id,
                "action": event.action.value,
                "occurred": event.occurred_at,
                "metadata": _json(_metadata(event)),
            },
        )


def _metadata(event: AuditEvent) -> dict[str, object]:
    metadata = event.metadata
    if isinstance(metadata, GrantAuditMetadata):
        return {
            "grant_id": str(metadata.grant_id),
            "recipient_id": str(metadata.recipient_id),
            "grant_kind": metadata.grant_kind.value,
            "expires_at": metadata.expires_at.isoformat(),
        }
    if isinstance(metadata, SupportAuditMetadata):
        return {"account_id": str(metadata.account_id), "status": metadata.status.value}
    return {
        "account_id": str(metadata.account_id),
        "created_at": metadata.created_at.isoformat(),
        "support_status": metadata.support_status.value,
    }


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))
