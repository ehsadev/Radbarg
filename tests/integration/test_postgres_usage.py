import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text

from entitlements.policy import QuotaLimits
from entitlements.usage import PostgresUsageStore, Reservation
from identity.postgres import PostgresIdentityStore

DATABASE_URL = os.environ.get("RADBARG_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    DATABASE_URL is None, reason="requires migrated PostgreSQL"
)


def test_quota_reservation_serializes_competing_operations_and_retries() -> None:
    assert DATABASE_URL is not None
    engine = create_engine(DATABASE_URL)
    now = datetime.now(UTC)
    account = (
        PostgresIdentityStore(engine)
        .find_or_create_external_account("usage-test", uuid4().hex, None, False, now)
        .id
    )
    store = PostgresUsageStore(engine)
    first, second = uuid4(), uuid4()
    limits = QuotaLimits({"answers": 1})
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(
                pool.map(
                    lambda op: store.reserve(account, "answers", op, now, limits),
                    [first, second],
                )
            )
        assert sorted(results) == [Reservation.DENIED, Reservation.RESERVED]
        winner = first if results[0] == Reservation.RESERVED else second
        assert (
            store.reserve(account, "answers", winner, now, limits)
            == Reservation.ALREADY_RESERVED
        )
        with pytest.raises(ValueError, match="different amount"):
            store.reserve(account, "answers", winner, now, limits, amount=2)
    finally:
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM users WHERE id=:id"), {"id": account})
        engine.dispose()
