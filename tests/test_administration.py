from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from administration import (
    AccountSummary,
    AdminAction,
    AdministrationService,
    AdminPrincipal,
    AuditEvent,
    GrantAuditMetadata,
    SupportStatus,
)
from administration.service import AccountNotFound, AdministrationTransaction
from entitlements import AccessGrant, GrantKind, QuotaLimits

NOW = datetime(2026, 11, 23, tzinfo=UTC)


class MemoryStore:
    def __init__(self) -> None:
        self.accounts: dict[UUID, AccountSummary] = {}
        self.grants: dict[UUID, AccessGrant] = {}
        self.audit: list[AuditEvent] = []
        self.statuses: dict[UUID, SupportStatus] = {}
        self.transactions = 0
        self.fail_audit = False

    @contextmanager
    def transaction(self) -> Iterator[AdministrationTransaction]:
        self.transactions += 1
        accounts = self.accounts.copy()
        grants = self.grants.copy()
        audit = self.audit.copy()
        statuses = self.statuses.copy()

        class Transaction:
            def get_account_summary(_, account_id: UUID) -> AccountSummary | None:
                return accounts.get(account_id)

            def save_grant(_, grant: AccessGrant) -> UUID:
                grants[grant_id] = grant
                return grant_id

            def get_grant_for_update(_, grant_id: UUID) -> AccessGrant | None:
                return grants.get(grant_id)

            def save_revoked_grant(_, grant_id: UUID, grant: AccessGrant) -> None:
                grants[grant_id] = grant

            def set_support_status(_, account_id: UUID, status: SupportStatus) -> None:
                statuses[account_id] = status

            def append_audit(_, event: AuditEvent) -> None:
                if self.fail_audit:
                    raise RuntimeError("audit insert failed")
                audit.append(event)

        grant_id = uuid4()
        try:
            yield Transaction()
        except Exception:
            raise
        else:
            self.accounts, self.grants, self.audit, self.statuses = (
                accounts,
                grants,
                audit,
                statuses,
            )


def _principal(account_id: UUID, *permissions: AdminAction) -> AdminPrincipal:
    return AdminPrincipal(account_id, frozenset(permissions))


def _grant(actor_id: UUID, recipient_id: UUID) -> AccessGrant:
    return AccessGrant(
        GrantKind.GIFT,
        str(actor_id),
        str(recipient_id),
        "support extension",
        datetime(2026, 11, 1, tzinfo=UTC),
        datetime(2026, 12, 1, tzinfo=UTC),
        QuotaLimits({"pages": 50}),
    )


def test_permissions_are_action_specific_and_checked_before_transaction() -> None:
    store = MemoryStore()
    service = AdministrationService(store)
    actor, target = uuid4(), uuid4()
    with pytest.raises(PermissionError):
        service.set_support_status(
            _principal(actor, AdminAction.LOOKUP_ACCOUNT),
            target,
            SupportStatus.REVIEW,
            at=NOW,
        )
    assert store.transactions == 0


def test_account_lookup_returns_bounded_summary_and_audits_operation() -> None:
    store = MemoryStore()
    actor, target = uuid4(), uuid4()
    summary = AccountSummary(
        target, datetime(2026, 1, 1, tzinfo=UTC), SupportStatus.NORMAL
    )
    store.accounts[target] = summary
    result = AdministrationService(store).lookup_account(
        _principal(actor, AdminAction.LOOKUP_ACCOUNT), target, at=NOW
    )
    assert result == summary
    event = store.audit[0]
    assert (event.actor_id, event.target_id, event.action, event.occurred_at) == (
        actor,
        str(target),
        AdminAction.LOOKUP_ACCOUNT,
        NOW,
    )
    assert event.metadata == summary


def test_grant_write_and_typed_audit_are_committed_together() -> None:
    store = MemoryStore()
    actor, recipient = uuid4(), uuid4()
    store.accounts[recipient] = AccountSummary(recipient, NOW, SupportStatus.NORMAL)
    grant = _grant(actor, recipient)
    grant_id = AdministrationService(store).issue_grant(
        _principal(actor, AdminAction.ISSUE_GRANT), grant, at=NOW
    )
    assert next(iter(store.grants.values())) == grant
    event = store.audit[0]
    assert event.action is AdminAction.ISSUE_GRANT
    assert event.metadata == GrantAuditMetadata(
        grant_id, recipient, GrantKind.GIFT, grant.expires_at
    )
    assert "secret" not in repr(event.metadata).casefold()


def test_grant_cannot_be_issued_as_another_actor() -> None:
    store = MemoryStore()
    with pytest.raises(PermissionError):
        AdministrationService(store).issue_grant(
            _principal(uuid4(), AdminAction.ISSUE_GRANT),
            _grant(uuid4(), uuid4()),
            at=NOW,
        )
    assert store.transactions == 0


def test_grant_recipient_must_exist() -> None:
    store = MemoryStore()
    actor = uuid4()
    with pytest.raises(AccountNotFound):
        AdministrationService(store).issue_grant(
            _principal(actor, AdminAction.ISSUE_GRANT), _grant(actor, uuid4()), at=NOW
        )
    assert store.grants == {}
    assert store.audit == []


def test_revoke_appends_audit_and_second_revoke_is_idempotent() -> None:
    store = MemoryStore()
    actor, recipient, grant_id = uuid4(), uuid4(), uuid4()
    original = _grant(actor, recipient)
    store.grants[grant_id] = original
    store.accounts[recipient] = AccountSummary(recipient, NOW, SupportStatus.NORMAL)
    service = AdministrationService(store)
    revoked = service.revoke_grant(
        _principal(actor, AdminAction.REVOKE_GRANT), grant_id, at=NOW
    )
    assert revoked.revoked_at == NOW
    assert len(store.audit) == 1
    assert (
        service.revoke_grant(
            _principal(actor, AdminAction.REVOKE_GRANT), grant_id, at=NOW
        )
        == revoked
    )
    assert len(store.audit) == 1


def test_support_status_change_is_audited_and_audit_failure_rolls_back() -> None:
    store = MemoryStore()
    actor, target = uuid4(), uuid4()
    store.accounts[target] = AccountSummary(target, NOW, SupportStatus.NORMAL)
    service = AdministrationService(store)
    service.set_support_status(
        _principal(actor, AdminAction.SET_SUPPORT_STATUS),
        target,
        SupportStatus.REVIEW,
        at=NOW,
    )
    assert store.statuses[target] is SupportStatus.REVIEW
    assert store.audit[-1].action is AdminAction.SET_SUPPORT_STATUS

    store.fail_audit = True
    with pytest.raises(RuntimeError, match="audit insert failed"):
        service.set_support_status(
            _principal(actor, AdminAction.SET_SUPPORT_STATUS),
            target,
            SupportStatus.SUSPENDED,
            at=NOW,
        )
    assert store.statuses[target] is SupportStatus.REVIEW
    assert len(store.audit) == 1


def test_naive_audit_time_is_rejected() -> None:
    store = MemoryStore()
    with pytest.raises(ValueError):
        AdministrationService(store).lookup_account(
            _principal(uuid4(), AdminAction.LOOKUP_ACCOUNT),
            uuid4(),
            at=datetime(2026, 1, 1),
        )
