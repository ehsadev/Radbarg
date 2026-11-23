from unittest.mock import create_autospec
from uuid import uuid4

from answers.application import AnswerProvider
from conversations.account_answering import AccountAnswerer
from conversations.service import AnswerTurn, ConversationAnswerer
from entitlements.policy import EffectiveEntitlement, QuotaLimits
from entitlements.postgres import PostgresEntitlements
from entitlements.usage import PostgresUsageStore, Reservation
from hosted_models.catalog import HostedModelCatalog
from providers.settings import ProviderSettingsForUse, ProviderSettingsService


def test_personal_provider_is_resolved_for_the_session_owner_with_quota() -> None:
    account = uuid4()
    entitlements = create_autospec(PostgresEntitlements, instance=True)
    limits = QuotaLimits({"answers": 1})
    entitlements.resolve.return_value = EffectiveEntitlement("gift", limits)
    usage = create_autospec(PostgresUsageStore, instance=True)
    usage.reserve.return_value = Reservation.RESERVED
    settings = create_autospec(ProviderSettingsService, instance=True)
    decrypted = ProviderSettingsForUse(
        account, "https://allowed.test", "vendor-model", "private-key"
    )
    settings.get_for_use.return_value = decrypted
    personal = create_autospec(lambda value: None)
    personal.return_value = create_autospec(AnswerProvider, instance=True)
    configured_answerer = create_autospec(ConversationAnswerer, instance=True)
    expected = AnswerTurn("controlled answer", "complete", ())
    configured_answerer.answer.return_value = expected
    build_answerer = create_autospec(lambda provider: None)
    build_answerer.return_value = configured_answerer
    answerer = AccountAnswerer(
        entitlements,
        usage,
        HostedModelCatalog([]),
        {},
        "hosted",
        build_answerer,
        settings=settings,
        build_personal=personal,
    )
    assert answerer.answer(account, (), "question") == expected
    settings.get_for_use.assert_called_once_with(account)
    personal.assert_called_once_with(decrypted)
    build_answerer.assert_called_once_with(personal.return_value)
    assert usage.reserve.call_args.args[:2] == (account, "answers")
    configured_answerer.answer.assert_called_once_with(account, (), "question")
