"""Opt-in PostgreSQL checks for durable billing transactions."""

import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from billing import (
    BillingEvent,
    BillingService,
    EventOutcome,
    InvalidBillingEvent,
    VerificationError,
)
from billing.postgres import PostgresBillingStore
from entitlements.policy import QuotaLimits, SubscriptionStatus
from identity.postgres import PostgresIdentityStore

DATABASE_URL = os.environ.get("RADBARG_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set RADBARG_TEST_DATABASE_URL to a disposable migrated PostgreSQL database",
)


class FixedVerifier:
    def __init__(self, event: BillingEvent) -> None:
        self.event = event

    def verify(self, payload: bytes, signature: str) -> BillingEvent:
        if payload != b"verified" or signature != "valid":
            raise VerificationError("invalid")
        return self.event


def test_postgres_billing_is_durable_idempotent_and_rolls_back() -> None:
    assert DATABASE_URL is not None
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    account_id = (
        PostgresIdentityStore(engine)
        .find_or_create_external_account(
            "billing-test", str(uuid4()), None, False, datetime.now(UTC)
        )
        .id
    )
    start = datetime(2026, 1, 1, tzinfo=UTC)

    def event(event_id: str, revision: int, owner: str | None = None) -> BillingEvent:
        return BillingEvent(
            provider="test-provider",
            event_id=event_id,
            subscription_id="sub-" + str(account_id),
            revision=revision,
            account_id=owner or str(account_id),
            plan_id="basic",
            period_start=start,
            period_end=start + timedelta(days=31),
            limits=QuotaLimits({"pages": 20}),
            status=SubscriptionStatus.ACTIVE,
        )

    try:
        service = BillingService(
            FixedVerifier(event("evt-first", 1)), PostgresBillingStore(engine)
        )
        assert service.process(b"verified", "valid") == EventOutcome.APPLIED
        assert service.process(b"verified", "valid") == EventOutcome.DUPLICATE
        stale = BillingService(
            FixedVerifier(event("evt-stale", 1)), PostgresBillingStore(engine)
        )
        assert stale.process(b"verified", "valid") == EventOutcome.STALE
        with Session(engine) as session:
            row = (
                session.execute(
                    text(
                        "SELECT revision, quota_limits FROM billing_subscriptions WHERE provider='test-provider' AND subscription_id=:id"
                    ),
                    {"id": "sub-" + str(account_id)},
                )
                .mappings()
                .one()
            )
            assert row["revision"] == 1
            assert row["quota_limits"] == {"pages": 20}

        # A failed account consistency check must roll back the event reservation too.
        with pytest.raises(InvalidBillingEvent, match="subscription account mismatch"):
            BillingService(
                FixedVerifier(event("evt-mismatch", 2, str(uuid4()))),
                PostgresBillingStore(engine),
            ).process(b"verified", "valid")
        with Session(engine) as session:
            assert (
                session.scalar(
                    text(
                        "SELECT count(*) FROM billing_events WHERE event_id='evt-mismatch'"
                    )
                )
                == 0
            )
    finally:
        with Session(engine) as session, session.begin():
            session.execute(
                text("DELETE FROM billing_events WHERE provider='test-provider'")
            )
            session.execute(text("DELETE FROM users WHERE id=:id"), {"id": account_id})
        engine.dispose()
