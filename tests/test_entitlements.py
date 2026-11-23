from datetime import UTC, datetime

import pytest

from entitlements import (
    AccessGrant,
    GrantKind,
    MonthlySubscription,
    QuotaLimits,
    QuotaUsage,
    SubscriptionStatus,
    check_quota,
    create_grant,
    monthly_window,
    resolve_entitlement,
    revoke_grant,
)


def test_monthly_window_uses_utc_calendar_month_and_handles_year_boundary() -> None:
    start, end = monthly_window(datetime(2026, 12, 31, 23, tzinfo=UTC))
    assert start == datetime(2026, 12, 1, tzinfo=UTC)
    assert end == datetime(2027, 1, 1, tzinfo=UTC)


def test_subscription_is_active_only_inside_half_open_period() -> None:
    subscription = MonthlySubscription(
        "acct",
        "plan",
        datetime(2026, 1, 1, tzinfo=UTC),
        datetime(2026, 2, 1, tzinfo=UTC),
        QuotaLimits({"pages": 20}),
    )
    assert resolve_entitlement(
        "acct", datetime(2026, 1, 1, tzinfo=UTC), subscriptions=(subscription,)
    )
    assert (
        resolve_entitlement(
            "acct", datetime(2026, 2, 1, tzinfo=UTC), subscriptions=(subscription,)
        )
        is None
    )
    canceled = MonthlySubscription(
        "acct",
        "plan",
        subscription.period_start,
        subscription.period_end,
        subscription.limits,
        SubscriptionStatus.CANCELED,
    )
    assert (
        resolve_entitlement(
            "acct", datetime(2026, 1, 5, tzinfo=UTC), subscriptions=(canceled,)
        )
        is None
    )


def _grant(kind: GrantKind, issuer: str, limits: QuotaLimits) -> AccessGrant:
    return AccessGrant(
        kind,
        issuer,
        "acct",
        "support access",
        datetime(2026, 1, 1, tzinfo=UTC),
        datetime(2026, 2, 1, tzinfo=UTC),
        limits,
    )


def test_precedence_is_subscription_then_gift_then_test() -> None:
    now = datetime(2026, 1, 15, tzinfo=UTC)
    subscription = MonthlySubscription(
        "acct",
        "plan",
        datetime(2026, 1, 1, tzinfo=UTC),
        datetime(2026, 2, 1, tzinfo=UTC),
        QuotaLimits({"pages": 10}),
    )
    gift = _grant(GrantKind.GIFT, "gift-admin", QuotaLimits({"pages": 20}))
    test = _grant(GrantKind.TEST, "test-admin", QuotaLimits({"pages": 30}))
    paid = resolve_entitlement(
        "acct", now, subscriptions=(subscription,), grants=(gift,)
    )
    paid_with_grants = resolve_entitlement(
        "acct", now, subscriptions=(subscription,), grants=(gift, test)
    )
    gifted = resolve_entitlement("acct", now, grants=(gift, test))
    test_access = resolve_entitlement("acct", now, grants=(test,))
    assert paid is not None and paid.source == "subscription"
    assert paid_with_grants is not None and paid_with_grants.source == "subscription"
    assert gifted is not None and gifted.source == "gift"
    assert test_access is not None and test_access.source == "test"
    active_subscription = resolve_entitlement(
        "acct", now, subscriptions=(subscription,)
    )
    assert active_subscription is not None
    assert active_subscription.source == "subscription"
    assert (
        resolve_entitlement(
            "other", now, subscriptions=(subscription,), grants=(gift, test)
        )
        is None
    )


def test_grants_require_admin_and_can_be_revoked() -> None:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    end = datetime(2026, 2, 1, tzinfo=UTC)
    with pytest.raises(PermissionError):
        create_grant(
            kind=GrantKind.TEST,
            issuer_id="user",
            recipient_id="acct",
            reason="trial",
            starts_at=start,
            expires_at=end,
            limits=QuotaLimits({}),
            issuer_is_admin=False,
        )
    grant = create_grant(
        kind=GrantKind.TEST,
        issuer_id="admin",
        recipient_id="acct",
        reason="trial",
        starts_at=start,
        expires_at=end,
        limits=QuotaLimits({"pages": 10}),
        issuer_is_admin=True,
    )
    with pytest.raises(PermissionError):
        revoke_grant(grant, at=start, actor_is_admin=False)
    revoked = revoke_grant(
        grant, at=datetime(2026, 1, 10, tzinfo=UTC), actor_is_admin=True
    )
    assert (
        resolve_entitlement("acct", datetime(2026, 1, 9, tzinfo=UTC), grants=(revoked,))
        is not None
    )
    assert (
        resolve_entitlement(
            "acct", datetime(2026, 1, 10, tzinfo=UTC), grants=(revoked,)
        )
        is None
    )
    assert revoke_grant(revoked, at=end, actor_is_admin=True) == revoked


def test_quota_decision_includes_exact_boundary_and_rejects_overage() -> None:
    limits = QuotaLimits({"pages": 10})
    assert check_quota(limits, QuotaUsage({"pages": 8}), "pages", 2).allowed
    decision = check_quota(limits, QuotaUsage({"pages": 8}), "pages", 3)
    assert not decision.allowed
    assert decision.reason == "limit_exceeded"
    assert not check_quota(limits, QuotaUsage({}), "unknown").allowed
    with pytest.raises(ValueError):
        check_quota(limits, QuotaUsage({}), "pages", -1)


def test_policy_rejects_naive_datetimes_and_invalid_limits() -> None:
    with pytest.raises(ValueError):
        monthly_window(datetime(2026, 1, 1))
    with pytest.raises(ValueError):
        QuotaLimits({"pages": -1})
