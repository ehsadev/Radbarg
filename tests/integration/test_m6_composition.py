"""Local M6 flow with real persistence and controlled external boundaries."""

import hmac
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import create_autospec
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import pytest
from cryptography.fernet import Fernet, MultiFernet
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from answers.application import AnswerProvider
from api.app import create_app
from billing.http import create_billing_router
from billing.postgres import PostgresBillingStore
from billing.service import BillingEvent, BillingService, VerificationError
from conversations.account_answering import AccountAnswerer
from conversations.service import AnswerTurn, ConversationAnswerer
from entitlements.policy import QuotaLimits, SubscriptionStatus
from entitlements.postgres import PostgresEntitlements
from entitlements.usage import PostgresUsageStore
from hosted_models.catalog import HostedModel, HostedModelCatalog
from identity.http import SESSION_COOKIE, create_identity_router
from identity.oidc import OidcChallengeFlow, OidcCodeExchanger
from identity.postgres import PostgresIdentityStore
from identity.service import IdentityService
from providers.settings import ProviderSettingsService
from providers.settings_http import create_provider_settings_router
from providers.settings_postgres import PostgresProviderSettingsStore

DATABASE_URL = os.environ.get("RADBARG_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    DATABASE_URL is None, reason="requires disposable migrated PostgreSQL"
)


def test_local_account_payment_and_model_composition(tmp_path: Path) -> None:
    assert DATABASE_URL is not None
    origin = "https://radbarg.test"
    headers = {"Origin": origin}
    engine = create_engine(DATABASE_URL, hide_parameters=True)
    identity_store = PostgresIdentityStore(engine)
    identity = IdentityService(identity_store)
    links: dict[str, str] = {}
    accounts: list[UUID] = []

    class Mail:
        def send_sign_in_link(self, email: str, redemption_url: str) -> None:
            links[email] = redemption_url

    provider = create_autospec(AnswerProvider, instance=True)
    generated = create_autospec(ConversationAnswerer, instance=True)
    generated.answer.return_value = AnswerTurn("Controlled answer", "complete", ())
    builder = create_autospec(lambda client: generated)
    builder.return_value = generated
    model = AccountAnswerer(
        PostgresEntitlements(engine),
        PostgresUsageStore(engine),
        HostedModelCatalog([HostedModel("test-model", "Test model", "controlled")]),
        {"test-model": provider},
        "test-model",
        builder,
    )
    settings = ProviderSettingsService(
        PostgresProviderSettingsStore(engine),
        MultiFernet([Fernet(Fernet.generate_key())]),
        allowed_origins=frozenset({"https://model.test"}),
    )
    app = create_app(
        None,
        engine,
        file_root=str(tmp_path),
        conversation_answerer=model,
        sessions=identity,
        browser_origin=origin,
    )
    app.include_router(
        create_identity_router(
            identity,
            OidcChallengeFlow(identity_store),
            create_autospec(OidcCodeExchanger, instance=True),
            Mail(),
            lambda authorization: "https://google.test/authorize",
            origin=origin,
        )
    )
    app.include_router(create_provider_settings_router(settings))
    try:
        with (
            TestClient(app, base_url=origin) as first,
            TestClient(app, base_url=origin) as second,
        ):
            for client in (first, second):
                email = f"{uuid4().hex}@example.test"
                assert (
                    client.post(
                        "/auth/email", headers=headers, json={"email": email}
                    ).status_code
                    == 202
                )
                token = parse_qs(urlsplit(links[email]).fragment)["token"][0]
                assert (
                    client.post(
                        "/auth/redeem", headers=headers, json={"token": token}
                    ).status_code
                    == 200
                )
                signed_in = identity.resolve_session(
                    client.cookies[SESSION_COOKIE], datetime.now(UTC)
                )
                assert signed_in is not None
                accounts.append(signed_in)
            account = identity.resolve_session(
                first.cookies[SESSION_COOKIE], datetime.now(UTC)
            )
            assert account is not None
            saved = first.put(
                "/account/provider",
                headers=headers,
                json={
                    "endpoint_origin": "https://model.test",
                    "model_id": "fake",
                    "api_key": "private-credential",
                },
            )
            assert saved.status_code == 200 and "private-credential" not in saved.text
            assert second.get("/account/provider").json() is None
            created = first.post("/conversations", headers=headers, json={})
            assert created.status_code == 201
            path = f"/conversations/{created.json()['id']}/messages"
            assert second.get(path).status_code == 404
            assert (
                first.post(
                    path, headers=headers, json={"content": "Question"}
                ).status_code
                == 403
            )
            now = datetime.now(UTC)
            event = BillingEvent(
                "controlled",
                uuid4().hex,
                uuid4().hex,
                1,
                str(account),
                "test-plan",
                now - timedelta(days=1),
                now + timedelta(days=1),
                QuotaLimits({"answers": 1}),
                SubscriptionStatus.ACTIVE,
            )

            class Verifier:
                def verify(self, payload: bytes, signature: str) -> BillingEvent:
                    if (
                        not hmac.compare_digest(
                            signature,
                            hmac.digest(b"local-fixture", payload, "sha256").hex(),
                        )
                        or payload != b"controlled-event"
                    ):
                        raise VerificationError("invalid controlled event")
                    return event

            # A separate app is used because FastAPI freezes its router after startup.
            billing_app = create_app(
                None,
                engine,
                file_root=str(tmp_path),
                conversation_answerer=model,
                sessions=identity,
                browser_origin=origin,
            )
            billing_app.include_router(
                create_billing_router(
                    BillingService(Verifier(), PostgresBillingStore(engine)),
                    signature_header="X-Test-Signature",
                )
            )
            with TestClient(billing_app, base_url=origin) as webhook:
                assert (
                    webhook.post(
                        "/billing/webhook", content=b"controlled-event"
                    ).status_code
                    == 400
                )
                signature = {
                    "X-Test-Signature": hmac.digest(
                        b"local-fixture", b"controlled-event", "sha256"
                    ).hex()
                }
                assert webhook.post(
                    "/billing/webhook", content=b"controlled-event", headers=signature
                ).json() == {"outcome": "applied"}
                assert webhook.post(
                    "/billing/webhook", content=b"controlled-event", headers=signature
                ).json() == {"outcome": "duplicate"}
            answered = first.post(path, headers=headers, json={"content": "Question"})
            assert answered.status_code == 200 and "Controlled answer" in answered.text
            pdf = Path("data/m1/en-library.pdf").read_bytes()
            uploaded = first.post(
                "/documents",
                headers=headers,
                files={"upload": ("library.pdf", pdf, "application/pdf")},
            )
            assert uploaded.status_code == 202
            document_path = f"/documents/{uploaded.json()['document_id']}"
            assert first.get(document_path).status_code == 200
            assert second.get(document_path).status_code == 404
            assert (
                first.post(path, headers=headers, json={"content": "Again"}).status_code
                == 429
            )
            builder.assert_called_once_with(provider)
            assert first.post("/auth/logout", headers=headers).status_code == 204
            assert first.get(path).status_code == 401
    finally:
        try:
            if accounts:
                with engine.begin() as connection:
                    parameters = {"accounts": accounts}
                    connection.execute(
                        text("DELETE FROM conversations WHERE owner_id=ANY(:accounts)"),
                        parameters,
                    )
                    connection.execute(
                        text(
                            "DELETE FROM ingestion_jobs WHERE document_id IN (SELECT id FROM documents WHERE owner_id=ANY(:accounts))"
                        ),
                        parameters,
                    )
                    connection.execute(
                        text("DELETE FROM documents WHERE owner_id=ANY(:accounts)"),
                        parameters,
                    )
                    connection.execute(
                        text("DELETE FROM users WHERE id=ANY(:accounts)"), parameters
                    )
        finally:
            engine.dispose()
