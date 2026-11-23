"""Verified, idempotent subscription event application."""

from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from entitlements.policy import QuotaLimits, SubscriptionStatus


class InvalidBillingEvent(ValueError):
    """A signed provider message could not be verified or was malformed."""


class EventOutcome(StrEnum):
    APPLIED = "applied"
    DUPLICATE = "duplicate"
    STALE = "stale"


class VerificationError(ValueError):
    """Expected rejection for an invalid signature or provider payload."""


@dataclass(frozen=True)
class BillingEvent:
    """Typed subscription update emitted by a trusted verifier adapter."""

    provider: str
    event_id: str
    subscription_id: str
    revision: int
    account_id: str
    plan_id: str
    period_start: datetime
    period_end: datetime
    limits: QuotaLimits
    status: SubscriptionStatus

    def __post_init__(self) -> None:
        required = (
            self.provider,
            self.event_id,
            self.subscription_id,
            self.account_id,
            self.plan_id,
        )
        if any(not value.strip() for value in required):
            raise ValueError("billing event identifiers are required")
        if self.revision < 0:
            raise ValueError("billing event revision is invalid")
        if (
            self.period_start.tzinfo is None
            or self.period_start.utcoffset() is None
            or self.period_end.tzinfo is None
            or self.period_end.utcoffset() is None
        ):
            raise ValueError("billing event dates must be timezone-aware")
        if self.period_end <= self.period_start:
            raise ValueError("billing event period is invalid")


class BillingEventVerifier(Protocol):
    def verify(self, payload: bytes, signature: str) -> BillingEvent:
        """Verify raw provider data and return a typed trusted event."""
        ...


class BillingStore(Protocol):
    def transaction(
        self, provider: str, subscription_id: str
    ) -> AbstractContextManager["BillingTransaction"]:
        """Lock provider/subscription scope, including when no row exists.

        The transaction also enforces a unique provider/event ID reservation.
        Reservation, stale-event recording and subscription persistence commit
        together; exceptions roll all of them back.
        """
        ...


class BillingTransaction(Protocol):
    def reserve_event(self, provider: str, event_id: str) -> bool:
        """Reserve unique event identity; return false when already processed."""
        ...

    def get_subscription(self) -> BillingEvent | None:
        """Load the current subscription while holding the transaction lock."""
        ...

    def save_subscription(self, event: BillingEvent) -> None:
        """Persist the newer subscription snapshot in this transaction."""
        ...


class BillingService:
    def __init__(self, verifier: BillingEventVerifier, store: BillingStore) -> None:
        self._verifier = verifier
        self._store = store

    def process(self, payload: bytes, signature: str) -> EventOutcome:
        if not payload or not signature:
            raise InvalidBillingEvent("invalid billing event")
        try:
            event = self._verifier.verify(payload, signature)
        except VerificationError:
            raise InvalidBillingEvent("invalid billing event") from None
        with self._store.transaction(event.provider, event.subscription_id) as tx:
            if not tx.reserve_event(event.provider, event.event_id):
                return EventOutcome.DUPLICATE
            current = tx.get_subscription()
            if current is not None:
                if current.account_id != event.account_id:
                    raise InvalidBillingEvent("subscription account mismatch")
                if event.revision <= current.revision:
                    return EventOutcome.STALE
            tx.save_subscription(event)
            return EventOutcome.APPLIED
