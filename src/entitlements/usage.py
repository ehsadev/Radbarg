"""Atomic, retry-safe PostgreSQL usage reservations."""

import re
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import Engine, text

from entitlements.policy import QuotaLimits, QuotaUsage, check_quota, monthly_window


class Reservation(StrEnum):
    RESERVED = "reserved"
    ALREADY_RESERVED = "already_reserved"
    DENIED = "denied"


class PostgresUsageStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def reserve(
        self,
        account_id: UUID,
        quota: str,
        operation_id: UUID,
        at: datetime,
        limits: QuotaLimits,
        *,
        amount: int = 1,
    ) -> Reservation:
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", quota) or amount < 1:
            raise ValueError("invalid quota or reservation amount")
        start, _ = monthly_window(at)
        params = {
            "account": account_id,
            "quota": quota,
            "operation": operation_id,
            "start": start,
            "amount": amount,
        }
        with self._engine.begin() as connection:
            connection.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                {"key": f"usage:{account_id}:{quota}"},
            )
            previous = connection.execute(
                text(
                    "SELECT amount FROM usage_reservations WHERE account_id=:account AND quota=:quota AND operation_id=:operation"
                ),
                params,
            ).scalar_one_or_none()
            if previous is not None:
                if previous != amount:
                    raise ValueError("operation was reserved with a different amount")
                return Reservation.ALREADY_RESERVED
            used = connection.execute(
                text(
                    "SELECT COALESCE(sum(amount), 0) FROM usage_reservations WHERE account_id=:account AND quota=:quota AND window_start=:start"
                ),
                params,
            ).scalar_one()
            if not check_quota(
                limits, QuotaUsage({quota: int(used)}), quota, amount
            ).allowed:
                return Reservation.DENIED
            connection.execute(
                text(
                    "INSERT INTO usage_reservations (account_id, quota, operation_id, window_start, amount) VALUES (:account, :quota, :operation, :start, :amount)"
                ),
                params,
            )
            return Reservation.RESERVED
