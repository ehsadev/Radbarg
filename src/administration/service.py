"""Bounded admin operations with typed, secret-free append-only audit records."""

from __future__ import annotations

from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol
from uuid import UUID

from entitlements import AccessGrant, GrantKind, revoke_grant


class AdminAction(StrEnum):
    LOOKUP_ACCOUNT = "account.lookup"
    ISSUE_GRANT = "grant.issue"
    REVOKE_GRANT = "grant.revoke"
    SET_SUPPORT_STATUS = "support.status.set"


class SupportStatus(StrEnum):
    NORMAL = "normal"
    REVIEW = "review"
    SUSPENDED = "suspended"


@dataclass(frozen=True)
class AdminPrincipal:
    """Trusted actor derived from an authenticated session and server-side permissions."""

    account_id: UUID
    permissions: frozenset[AdminAction]


@dataclass(frozen=True)
class AccountSummary:
    account_id: UUID
    created_at: datetime
    support_status: SupportStatus


@dataclass(frozen=True)
class GrantAuditMetadata:
    grant_id: UUID
    recipient_id: UUID
    grant_kind: GrantKind
    expires_at: datetime


@dataclass(frozen=True)
class SupportAuditMetadata:
    account_id: UUID
    status: SupportStatus


type AuditMetadata = GrantAuditMetadata | SupportAuditMetadata | AccountSummary


@dataclass(frozen=True)
class AuditEvent:
    actor_id: UUID
    target_id: str
    action: AdminAction
    occurred_at: datetime
    metadata: AuditMetadata


class AdministrationTransaction(Protocol):
    """Methods in a transaction; append_audit must be insert-only and durable with writes."""

    def get_account_summary(self, account_id: UUID) -> AccountSummary | None: ...

    def save_grant(self, grant: AccessGrant) -> UUID: ...

    def get_grant_for_update(self, grant_id: UUID) -> AccessGrant | None:
        """Load while locking/serializing updates so only one concurrent revoke wins."""
        ...

    def save_revoked_grant(self, grant_id: UUID, grant: AccessGrant) -> None: ...

    def set_support_status(self, account_id: UUID, status: SupportStatus) -> None: ...

    def append_audit(self, event: AuditEvent) -> None: ...


class AdministrationStore(Protocol):
    def transaction(self) -> AbstractContextManager[AdministrationTransaction]: ...


class AccountNotFound(LookupError):
    pass


class GrantNotFound(LookupError):
    pass


class AdministrationService:
    def __init__(self, store: AdministrationStore) -> None:
        self._store = store

    def lookup_account(
        self, principal: AdminPrincipal, account_id: UUID, *, at: datetime
    ) -> AccountSummary:
        self._authorize(principal, AdminAction.LOOKUP_ACCOUNT)
        _require_aware(at)
        with self._store.transaction() as transaction:
            summary = transaction.get_account_summary(account_id)
            if summary is None:
                raise AccountNotFound(str(account_id))
            transaction.append_audit(
                AuditEvent(
                    principal.account_id,
                    str(account_id),
                    AdminAction.LOOKUP_ACCOUNT,
                    at,
                    summary,
                )
            )
            return summary

    def issue_grant(
        self, principal: AdminPrincipal, grant: AccessGrant, *, at: datetime
    ) -> UUID:
        self._authorize(principal, AdminAction.ISSUE_GRANT)
        _require_aware(at)
        if grant.issuer_id != str(principal.account_id):
            raise PermissionError("grant issuer must match the authenticated principal")
        try:
            recipient_id = UUID(grant.recipient_id)
        except ValueError as exc:
            raise ValueError("grant recipient_id must be a UUID") from exc
        with self._store.transaction() as transaction:
            if transaction.get_account_summary(recipient_id) is None:
                raise AccountNotFound(str(recipient_id))
            grant_id = transaction.save_grant(grant)
            metadata = GrantAuditMetadata(
                grant_id, recipient_id, grant.kind, grant.expires_at
            )
            transaction.append_audit(
                AuditEvent(
                    principal.account_id,
                    str(recipient_id),
                    AdminAction.ISSUE_GRANT,
                    at,
                    metadata,
                )
            )
            return grant_id

    def revoke_grant(
        self,
        principal: AdminPrincipal,
        grant_id: UUID,
        *,
        at: datetime,
    ) -> AccessGrant:
        self._authorize(principal, AdminAction.REVOKE_GRANT)
        _require_aware(at)
        with self._store.transaction() as transaction:
            grant = transaction.get_grant_for_update(grant_id)
            if grant is None:
                raise GrantNotFound(str(grant_id))
            updated = revoke_grant(grant, at=at, actor_is_admin=True)
            if updated is grant:
                return grant
            transaction.save_revoked_grant(grant_id, updated)
            transaction.append_audit(
                AuditEvent(
                    principal.account_id,
                    grant.recipient_id,
                    AdminAction.REVOKE_GRANT,
                    at,
                    GrantAuditMetadata(
                        grant_id,
                        UUID(grant.recipient_id),
                        grant.kind,
                        grant.expires_at,
                    ),
                )
            )
            return updated

    def set_support_status(
        self,
        principal: AdminPrincipal,
        account_id: UUID,
        status: SupportStatus,
        *,
        at: datetime,
    ) -> None:
        self._authorize(principal, AdminAction.SET_SUPPORT_STATUS)
        _require_aware(at)
        metadata = SupportAuditMetadata(account_id, status)
        with self._store.transaction() as transaction:
            if transaction.get_account_summary(account_id) is None:
                raise AccountNotFound(str(account_id))
            transaction.set_support_status(account_id, status)
            transaction.append_audit(
                AuditEvent(
                    principal.account_id,
                    str(account_id),
                    AdminAction.SET_SUPPORT_STATUS,
                    at,
                    metadata,
                )
            )

    @staticmethod
    def _authorize(principal: AdminPrincipal, action: AdminAction) -> None:
        if action not in principal.permissions:
            raise PermissionError(f"missing permission: {action.value}")


def _require_aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("datetime must be timezone-aware")
