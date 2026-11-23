"""PostgreSQL persistence for verified billing events."""

import json
from collections.abc import Iterator, Mapping
from contextlib import contextmanager

from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from billing.service import BillingEvent, BillingTransaction
from entitlements.policy import QuotaLimits, SubscriptionStatus


class PostgresBillingStore:
    """Transactional event ledger and subscription snapshots."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    @contextmanager
    def transaction(
        self, provider: str, subscription_id: str
    ) -> Iterator["_PostgresBillingTransaction"]:
        with Session(self._engine) as session, session.begin():
            # Advisory lock covers the absent-row case and serializes this subscription.
            session.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                {"key": json.dumps([provider, subscription_id], separators=(",", ":"))},
            )
            yield _PostgresBillingTransaction(session, provider, subscription_id)


class _PostgresBillingTransaction(BillingTransaction):
    def __init__(self, session: Session, provider: str, subscription_id: str) -> None:
        self._session = session
        self._provider = provider
        self._subscription_id = subscription_id

    def reserve_event(self, provider: str, event_id: str) -> bool:
        result = self._session.execute(
            text(
                "INSERT INTO billing_events (provider, event_id) VALUES (:provider, :event_id) "
                "ON CONFLICT (provider, event_id) DO NOTHING RETURNING event_id"
            ),
            {"provider": provider, "event_id": event_id},
        )
        return result.scalar_one_or_none() is not None

    def get_subscription(self) -> BillingEvent | None:
        row = (
            self._session.execute(
                text("""SELECT provider, event_id, subscription_id, revision, account_id,
                    plan_id, period_start, period_end, quota_limits, status
                FROM billing_subscriptions WHERE provider=:provider
                  AND subscription_id=:subscription_id"""),
                {"provider": self._provider, "subscription_id": self._subscription_id},
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            return None
        return BillingEvent(
            provider=row["provider"],
            event_id=row["event_id"],
            subscription_id=row["subscription_id"],
            revision=row["revision"],
            account_id=str(row["account_id"]),
            plan_id=row["plan_id"],
            period_start=row["period_start"],
            period_end=row["period_end"],
            limits=QuotaLimits(row["quota_limits"]),
            status=SubscriptionStatus(row["status"]),
        )

    def save_subscription(self, event: BillingEvent) -> None:
        self._session.execute(
            text("""INSERT INTO billing_subscriptions
                (provider, subscription_id, event_id, revision, account_id, plan_id,
                 period_start, period_end, quota_limits, status, updated_at)
                VALUES (:provider, :subscription_id, :event_id, :revision, :account_id,
                 :plan_id, :period_start, :period_end, CAST(:quota_limits AS jsonb), :status, now())
                ON CONFLICT (provider, subscription_id) DO UPDATE SET
                 event_id=EXCLUDED.event_id, revision=EXCLUDED.revision,
                 account_id=EXCLUDED.account_id, plan_id=EXCLUDED.plan_id,
                 period_start=EXCLUDED.period_start, period_end=EXCLUDED.period_end,
                 quota_limits=EXCLUDED.quota_limits, status=EXCLUDED.status,
                 updated_at=EXCLUDED.updated_at"""),
            {
                "provider": event.provider,
                "subscription_id": event.subscription_id,
                "event_id": event.event_id,
                "revision": event.revision,
                "account_id": event.account_id,
                "plan_id": event.plan_id,
                "period_start": event.period_start,
                "period_end": event.period_end,
                "quota_limits": _json(event.limits.values),
                "status": event.status.value,
            },
        )


def _json(values: Mapping[str, int]) -> str:
    return json.dumps(dict(values), sort_keys=True, separators=(",", ":"))
