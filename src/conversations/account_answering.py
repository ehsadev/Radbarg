"""Select a trusted model and reserve the account's answer quota."""

from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from uuid import UUID, uuid4

from answers.application import AnswerProvider, ProviderError
from conversations.service import AnswerTurn, ConversationAnswerer, MessageRecord
from entitlements.postgres import PostgresEntitlements
from entitlements.usage import PostgresUsageStore, Reservation
from hosted_models.catalog import HostedModelCatalog, ModelNotAvailable
from providers.settings import ProviderSettingsForUse, ProviderSettingsService


class AccountModelAccessDenied(ProviderError):
    """The account is ineligible for the requested model."""


class AccountAnswerQuotaExceeded(ProviderError):
    """The account has exhausted its configured answer quota."""


class AccountAnswerer:
    def __init__(
        self,
        entitlements: PostgresEntitlements,
        usage: PostgresUsageStore,
        catalog: HostedModelCatalog,
        hosted: Mapping[str, AnswerProvider],
        hosted_model_id: str,
        build_answerer: Callable[[AnswerProvider], ConversationAnswerer],
        *,
        settings: ProviderSettingsService | None = None,
        build_personal: Callable[[ProviderSettingsForUse], AnswerProvider]
        | None = None,
    ) -> None:
        self._entitlements = entitlements
        self._usage = usage
        self._catalog = catalog
        self._hosted = hosted
        self._hosted_model_id = hosted_model_id
        self._build_answerer = build_answerer
        self._settings = settings
        self._build_personal = build_personal

    def answer(
        self, owner_id: UUID, prior_messages: tuple[MessageRecord, ...], question: str
    ) -> AnswerTurn:
        now = datetime.now(UTC)
        entitlement = self._entitlements.resolve(owner_id, now)
        if entitlement is None:
            raise AccountModelAccessDenied("Account has no active model access")
        settings = (
            self._settings.get_for_use(owner_id)
            if self._settings is not None and self._build_personal is not None
            else None
        )
        if settings is not None and self._build_personal is not None:
            provider = self._build_personal(settings)
        else:
            try:
                model = self._catalog.resolve(
                    self._hosted_model_id,
                    has_entitlement=entitlement.source == "subscription",
                )
                provider = self._hosted[model.model_id]
            except (ModelNotAvailable, KeyError):
                raise AccountModelAccessDenied("Account model is unavailable") from None
        if (
            self._usage.reserve(owner_id, "answers", uuid4(), now, entitlement.limits)
            != Reservation.RESERVED
        ):
            raise AccountAnswerQuotaExceeded("Account answer quota is exhausted")
        return self._build_answerer(provider).answer(owner_id, prior_messages, question)
