from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest

from billing import (
    BillingEvent,
    BillingService,
    EventOutcome,
    InvalidBillingEvent,
    VerificationError,
)
from entitlements.policy import QuotaLimits, SubscriptionStatus


class FixedVerifier:
    def __init__(self, event: BillingEvent | None = None) -> None:
        self.event = event
        self.fail = False

    def verify(self, payload: bytes, signature: str) -> BillingEvent:
        if self.fail or signature != "valid-signature" or self.event is None:
            raise VerificationError("sensitive verifier detail")
        return self.event


class MemoryBillingStore:
    """Controlled transactional substitute exercising the store contract."""

    def __init__(self) -> None:
        self.events: set[tuple[str, str]] = set()
        self.subscriptions: dict[str, BillingEvent] = {}
        self.fail_after_record = False

    @contextmanager
    def transaction(
        self, provider: str, subscription_id: str
    ) -> Iterator["MemoryBillingTransaction"]:
        prior_events = self.events.copy()
        prior_subscriptions = self.subscriptions.copy()
        try:
            yield MemoryBillingTransaction(self, provider, subscription_id)
        except Exception:
            self.events = prior_events
            self.subscriptions = prior_subscriptions
            raise


class MemoryBillingTransaction:
    def __init__(
        self, store: MemoryBillingStore, provider: str, subscription_id: str
    ) -> None:
        self.store = store
        self.provider = provider
        self.subscription_id = subscription_id

    def reserve_event(self, provider: str, event_id: str) -> bool:
        key = (provider, event_id)
        if key in self.store.events:
            return False
        self.store.events.add(key)
        return True

    def get_subscription(self) -> BillingEvent | None:
        return self.store.subscriptions.get(self.subscription_id)

    def save_subscription(self, event: BillingEvent) -> None:
        if self.store.fail_after_record:
            raise RuntimeError("simulated transaction failure")
        self.store.subscriptions[self.subscription_id] = event


def make_event(
    event_id: str = "evt-1",
    revision: int = 1,
    status: SubscriptionStatus = SubscriptionStatus.ACTIVE,
) -> BillingEvent:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    return BillingEvent(
        provider="test-provider",
        event_id=event_id,
        subscription_id="sub-1",
        revision=revision,
        account_id="account-1",
        plan_id="plan-basic",
        period_start=start,
        period_end=start + timedelta(days=31),
        limits=QuotaLimits({"documents": 10}),
        status=status,
    )


def test_process_applies_verified_subscription_change() -> None:
    event = make_event()
    store = MemoryBillingStore()
    service = BillingService(FixedVerifier(event), store)

    assert (
        service.process(b"provider-payload", "valid-signature") == EventOutcome.APPLIED
    )
    assert store.subscriptions["sub-1"] == event
    assert (event.provider, event.event_id) in store.events


def test_invalid_verification_never_changes_store() -> None:
    store = MemoryBillingStore()
    service = BillingService(FixedVerifier(make_event()), store)
    with pytest.raises(InvalidBillingEvent) as exc_info:
        service.process(b"payload", "bad-signature")
    assert "sensitive" not in str(exc_info.value)
    assert not store.events
    assert not store.subscriptions
    with pytest.raises(InvalidBillingEvent):
        service.process(b"", "valid-signature")


def test_duplicate_and_reordered_events_never_regress_subscription() -> None:
    store = MemoryBillingStore()
    current = make_event("evt-new", 3, SubscriptionStatus.CANCELED)
    service = BillingService(FixedVerifier(current), store)
    assert service.process(b"payload", "valid-signature") == EventOutcome.APPLIED
    assert service.process(b"payload", "valid-signature") == EventOutcome.DUPLICATE

    old = make_event("evt-old", 2, SubscriptionStatus.ACTIVE)
    service = BillingService(FixedVerifier(old), store)
    assert service.process(b"payload", "valid-signature") == EventOutcome.STALE
    assert store.subscriptions["sub-1"] == current
    assert (old.provider, old.event_id) in store.events


def test_account_mismatch_rolls_back_reserved_event() -> None:
    store = MemoryBillingStore()
    current = make_event("evt-current", 1)
    BillingService(FixedVerifier(current), store).process(b"p", "valid-signature")
    mismatched = BillingEvent(
        "test-provider",
        "evt-mismatch",
        "sub-1",
        2,
        "other-account",
        "plan-basic",
        current.period_start,
        current.period_end,
        current.limits,
        SubscriptionStatus.ACTIVE,
    )
    with pytest.raises(InvalidBillingEvent, match="account"):
        BillingService(FixedVerifier(mismatched), store).process(
            b"p", "valid-signature"
        )
    assert (mismatched.provider, mismatched.event_id) not in store.events
    assert store.subscriptions["sub-1"] == current


def test_store_rolls_back_event_record_if_subscription_update_fails() -> None:
    store = MemoryBillingStore()
    event = make_event()
    store.fail_after_record = True
    with pytest.raises(RuntimeError, match="transaction"):
        BillingService(FixedVerifier(event), store).process(b"p", "valid-signature")
    assert not store.events
    assert not store.subscriptions


def test_typed_event_rejects_invalid_values() -> None:
    with pytest.raises(ValueError):
        make_event(event_id="")
    with pytest.raises(ValueError):
        make_event(revision=-1)
    start = datetime(2026, 1, 1)
    with pytest.raises(ValueError):
        BillingEvent(
            "provider",
            "event",
            "subscription",
            1,
            "account",
            "plan",
            start,
            start + timedelta(days=1),
            QuotaLimits({}),
            SubscriptionStatus.ACTIVE,
        )
    with pytest.raises(ValueError):
        make_event().__class__(
            "provider",
            "event",
            "subscription",
            1,
            "account",
            "plan",
            datetime(2026, 1, 1, tzinfo=UTC),
            datetime(2025, 1, 1, tzinfo=UTC),
            QuotaLimits({}),
            SubscriptionStatus.ACTIVE,
        )
