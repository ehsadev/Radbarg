"""Pure entitlement rules; persistence, transport and commercial values are callers' concern."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from types import MappingProxyType


class GrantKind(StrEnum):
    GIFT = "gift"
    TEST = "test"


class SubscriptionStatus(StrEnum):
    ACTIVE = "active"
    CANCELED = "canceled"
    PAST_DUE = "past_due"
    REFUNDED = "refunded"


_PrecedenceKey = tuple[int, float, float, str, tuple[tuple[str, int], ...]]


@dataclass(frozen=True)
class QuotaLimits:
    """Named limits supplied by a product plan; absent values mean unconfigured."""

    values: Mapping[str, int]

    def __post_init__(self) -> None:
        if any(not key or value < 0 for key, value in self.values.items()):
            raise ValueError("quota names must be nonempty and values nonnegative")
        object.__setattr__(self, "values", MappingProxyType(dict(self.values)))


@dataclass(frozen=True)
class QuotaUsage:
    values: Mapping[str, int]

    def __post_init__(self) -> None:
        if any(not key or value < 0 for key, value in self.values.items()):
            raise ValueError("usage names must be nonempty and values nonnegative")
        object.__setattr__(self, "values", MappingProxyType(dict(self.values)))


@dataclass(frozen=True)
class MonthlySubscription:
    account_id: str
    plan_id: str
    period_start: datetime
    period_end: datetime
    limits: QuotaLimits
    status: SubscriptionStatus = SubscriptionStatus.ACTIVE

    def __post_init__(self) -> None:
        _validate_window(self.period_start, self.period_end)
        if not self.account_id or not self.plan_id:
            raise ValueError("account_id and plan_id are required")


@dataclass(frozen=True)
class AccessGrant:
    kind: GrantKind
    issuer_id: str
    recipient_id: str
    reason: str
    starts_at: datetime
    expires_at: datetime
    limits: QuotaLimits
    revoked_at: datetime | None = None

    def __post_init__(self) -> None:
        _validate_window(self.starts_at, self.expires_at)
        if not self.issuer_id or not self.recipient_id or not self.reason.strip():
            raise ValueError("issuer, recipient and reason are required")
        if self.revoked_at is not None:
            _require_aware(self.revoked_at)


@dataclass(frozen=True)
class QuotaDecision:
    allowed: bool
    reason: str
    limit: int | None
    used: int
    requested: int


@dataclass(frozen=True)
class EffectiveEntitlement:
    source: str
    limits: QuotaLimits


def monthly_window(at: datetime) -> tuple[datetime, datetime]:
    """Return the UTC calendar-month half-open window containing ``at``."""
    _require_aware(at)
    instant = at.astimezone(UTC)
    start = instant.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if start.month == 12:
        end = start.replace(year=start.year + 1, month=1)
    else:
        end = start.replace(month=start.month + 1)
    return start, end


def create_grant(
    *,
    kind: GrantKind,
    issuer_id: str,
    recipient_id: str,
    reason: str,
    starts_at: datetime,
    expires_at: datetime,
    limits: QuotaLimits,
    issuer_is_admin: bool,
) -> AccessGrant:
    """Create a gift or test grant only after the caller establishes admin authority."""
    if not issuer_is_admin:
        raise PermissionError("only an administrator may issue access grants")
    return AccessGrant(
        kind, issuer_id, recipient_id, reason, starts_at, expires_at, limits
    )


def revoke_grant(
    grant: AccessGrant, *, at: datetime, actor_is_admin: bool
) -> AccessGrant:
    if not actor_is_admin:
        raise PermissionError("only an administrator may revoke access grants")
    _require_aware(at)
    if grant.revoked_at is not None:
        return grant
    return AccessGrant(
        grant.kind,
        grant.issuer_id,
        grant.recipient_id,
        grant.reason,
        grant.starts_at,
        grant.expires_at,
        grant.limits,
        at,
    )


def resolve_entitlement(
    account_id: str,
    at: datetime,
    *,
    subscriptions: tuple[MonthlySubscription, ...] = (),
    grants: tuple[AccessGrant, ...] = (),
) -> EffectiveEntitlement | None:
    """Resolve active access. Precedence: subscription, gift grant, then test grant.

    Within a tier, newest start wins, then latest expiry, then stable source ID.
    A grant is account scoped and effective on [starts_at, expires_at).
    """
    _require_aware(at)
    instant = at.astimezone(UTC)
    eligible: list[tuple[_PrecedenceKey, EffectiveEntitlement]] = []
    for grant in grants:
        if (
            grant.recipient_id == account_id
            and grant.starts_at <= instant < grant.expires_at
            and (grant.revoked_at is None or instant < grant.revoked_at)
        ):
            tier = 1 if grant.kind is GrantKind.GIFT else 2
            stable_key = (
                tier,
                -grant.starts_at.timestamp(),
                -grant.expires_at.timestamp(),
                grant.issuer_id,
                tuple(sorted(grant.limits.values.items())),
            )
            eligible.append(
                (stable_key, EffectiveEntitlement(grant.kind.value, grant.limits))
            )
    for subscription in subscriptions:
        if (
            subscription.account_id == account_id
            and subscription.status is SubscriptionStatus.ACTIVE
            and subscription.period_start <= instant < subscription.period_end
        ):
            stable_key = (
                0,
                -subscription.period_start.timestamp(),
                -subscription.period_end.timestamp(),
                subscription.plan_id,
                tuple(sorted(subscription.limits.values.items())),
            )
            eligible.append(
                (stable_key, EffectiveEntitlement("subscription", subscription.limits))
            )
    if not eligible:
        return None
    return min(eligible, key=lambda item: item[0])[1]


def check_quota(
    limits: QuotaLimits,
    usage: QuotaUsage,
    quota: str,
    requested: int = 1,
) -> QuotaDecision:
    if requested < 0:
        raise ValueError("requested amount must be nonnegative")
    used = usage.values.get(quota, 0)
    limit = limits.values.get(quota)
    if limit is None:
        return QuotaDecision(False, "quota_unconfigured", None, used, requested)
    allowed = used + requested <= limit
    return QuotaDecision(
        allowed, "within_limit" if allowed else "limit_exceeded", limit, used, requested
    )


def _require_aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("datetime must be timezone-aware")


def _validate_window(start: datetime, end: datetime) -> None:
    _require_aware(start)
    _require_aware(end)
    if end <= start:
        raise ValueError("window end must follow start")
