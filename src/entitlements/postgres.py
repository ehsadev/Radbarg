"""Resolve current account access from subscription and grant records."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import Engine, text

from entitlements.policy import (
    AccessGrant,
    EffectiveEntitlement,
    GrantKind,
    MonthlySubscription,
    QuotaLimits,
    SubscriptionStatus,
    resolve_entitlement,
)


class PostgresEntitlements:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def resolve(self, account: UUID, at: datetime) -> EffectiveEntitlement | None:
        with self._engine.connect() as connection:
            subscriptions = connection.execute(
                text("""SELECT plan_id, period_start, period_end, quota_limits, status
                FROM billing_subscriptions WHERE account_id=:account AND status='active'
                AND period_start <= :at AND :at < period_end"""),
                {"account": account, "at": at},
            ).mappings()
            active_subscriptions = tuple(
                MonthlySubscription(
                    str(account),
                    row["plan_id"],
                    row["period_start"],
                    row["period_end"],
                    QuotaLimits(row["quota_limits"]),
                    SubscriptionStatus(row["status"]),
                )
                for row in subscriptions
            )
            grants = connection.execute(
                text("""SELECT kind, issuer_id, reason, starts_at, expires_at, limits, revoked_at
                FROM access_grants WHERE recipient_id=:account AND starts_at <= :at
                AND :at < expires_at AND (revoked_at IS NULL OR :at < revoked_at)"""),
                {"account": account, "at": at},
            ).mappings()
            active_grants = tuple(
                AccessGrant(
                    GrantKind(row["kind"]),
                    str(row["issuer_id"]),
                    str(account),
                    row["reason"],
                    row["starts_at"],
                    row["expires_at"],
                    QuotaLimits(row["limits"]),
                    row["revoked_at"],
                )
                for row in grants
            )
        return resolve_entitlement(
            str(account), at, subscriptions=active_subscriptions, grants=active_grants
        )
