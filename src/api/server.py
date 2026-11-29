"""Environment-configured ASGI factory for the persistent document API."""

import os
from collections.abc import Sequence
from datetime import UTC, datetime
from urllib.parse import urlsplit
from uuid import UUID

from cryptography.fernet import Fernet, MultiFernet
from fastapi import FastAPI
from sqlalchemy import create_engine

from administration.http import create_administration_router
from administration.postgres import PostgresAdministrationStore
from administration.service import AdminAction, AdministrationService
from answers.application import ProviderError
from api.app import create_app as build_app
from api.frontend import mount_frontend
from conversations.account_answering import AccountAnswerer
from conversations.answering import PersistentRagAnswerer
from conversations.service import AnswerTurn, ConversationAnswerer, MessageRecord
from documents.adapters.ingestion import QdrantSearchIndex
from entitlements.postgres import PostgresEntitlements
from entitlements.usage import PostgresUsageStore
from hosted_models.catalog import HostedModel, HostedModelCatalog
from identity.google import GoogleOidc
from identity.http import create_identity_router
from identity.mail import SmtpEmailSender
from identity.oidc import OidcChallengeFlow
from identity.postgres import PostgresIdentityStore
from identity.service import IdentityService
from ingestion.embeddings import E5Encoder
from providers.openai_compatible import OpenAICompatibleProvider
from providers.settings import ProviderSettingsService
from providers.settings_http import create_provider_settings_router
from providers.settings_postgres import PostgresProviderSettingsStore


class LazyE5Encoder:
    def __init__(self) -> None:
        self._encoder: E5Encoder | None = None

    def _get(self) -> E5Encoder:
        if self._encoder is None:
            self._encoder = E5Encoder.load()
        return self._encoder

    def count_passage_tokens(self, text: str) -> int:
        return self._get().count_passage_tokens(text)

    def embed_passages(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        return self._get().embed_passages(texts)

    def embed_query(self, text: str) -> Sequence[float]:
        return self._get().embed_query(text)


class UnconfiguredAccountAnswerer:
    def answer(
        self, owner_id: UUID, prior_messages: tuple[MessageRecord, ...], question: str
    ) -> AnswerTurn:
        raise ProviderError("Account model routing is not configured")


def create_app() -> FastAPI:
    mode = os.environ.get("RADBARG_API_MODE", "local")
    if mode not in {"local", "accounts"}:
        raise ValueError("RADBARG_API_MODE must be local or accounts")
    engine = create_engine(
        os.environ["RADBARG_DATABASE_URL"], pool_pre_ping=True, hide_parameters=True
    )
    qdrant_url = os.environ.get("RADBARG_QDRANT_URL", "http://127.0.0.1:6333")
    qdrant_collection = os.environ.get("RADBARG_QDRANT_COLLECTION", "radbarg_chunks")
    qdrant_api_key = os.environ.get("RADBARG_QDRANT_API_KEY")
    answerer: ConversationAnswerer = (
        UnconfiguredAccountAnswerer()
        if mode == "accounts"
        else PersistentRagAnswerer(
            LazyE5Encoder(),
            QdrantSearchIndex(
                engine, qdrant_url, qdrant_collection, api_key=qdrant_api_key
            ),
            OpenAICompatibleProvider.from_environment(),
            max_tokens=int(os.environ.get("RADBARG_LLM_CONTEXT_BUDGET", "4096")),
            reserved_output_tokens=int(
                os.environ.get("RADBARG_LLM_MAX_OUTPUT_TOKENS", "512")
            ),
        )
    )
    origin = None
    sessions = None
    auth_router = None
    owner = None
    if mode == "accounts":
        origin = _account_origin(os.environ["RADBARG_PUBLIC_ORIGIN"])
        store = PostgresIdentityStore(engine)
        sessions = IdentityService(store)
        google = GoogleOidc(
            os.environ["RADBARG_GOOGLE_CLIENT_ID"],
            os.environ["RADBARG_GOOGLE_CLIENT_SECRET"],
            f"{origin}/auth/google/callback",
        )
        mail = SmtpEmailSender(
            os.environ["RADBARG_SMTP_HOST"],
            int(os.environ.get("RADBARG_SMTP_PORT", "465")),
            os.environ["RADBARG_SMTP_FROM"],
            os.environ["RADBARG_SMTP_USERNAME"],
            os.environ["RADBARG_SMTP_PASSWORD"],
        )
        auth_router = create_identity_router(
            sessions,
            OidcChallengeFlow(store),
            google,
            mail,
            google.authorization_url,
            origin=origin,
        )
        hosted_id = os.environ.get("RADBARG_HOSTED_MODEL_ID")
        if hosted_id:
            hosted = OpenAICompatibleProvider(
                os.environ["RADBARG_HOSTED_ENDPOINT"],
                os.environ["RADBARG_HOSTED_UPSTREAM_MODEL"],
                os.environ["RADBARG_HOSTED_API_KEY"],
                debug_logging=False,
                max_output_tokens=512,
                response_byte_limit=512 * 1024,
            )
            embedder = LazyE5Encoder()
            index = QdrantSearchIndex(
                engine, qdrant_url, qdrant_collection, api_key=qdrant_api_key
            )
            answerer = AccountAnswerer(
                PostgresEntitlements(engine),
                PostgresUsageStore(engine),
                HostedModelCatalog([HostedModel(hosted_id, hosted_id, "configured")]),
                {hosted_id: hosted},
                hosted_id,
                lambda provider: PersistentRagAnswerer(embedder, index, provider),
            )
    else:
        owner = os.environ["RADBARG_LOCAL_OWNER_ID"]
    app = build_app(
        owner,
        engine,
        os.environ.get("RADBARG_FILE_ROOT", "data/documents"),
        qdrant_url,
        qdrant_collection,
        qdrant_api_key,
        answerer,
        sessions=sessions,
        browser_origin=origin,
    )
    if auth_router is not None:
        app.include_router(auth_router)
        access = PostgresEntitlements(engine)

        def upload_limit(account_id: UUID) -> int:
            entitlement = access.resolve(account_id, datetime.now(UTC))
            return (
                0
                if entitlement is None
                else entitlement.limits.values.get("file_bytes", 0)
            )

        app.state.resolve_upload_limit = upload_limit
        administrator_ids = frozenset(
            UUID(value.strip())
            for value in os.environ.get("RADBARG_ADMIN_ACCOUNT_IDS", "").split(",")
            if value.strip()
        )
        if administrator_ids:
            app.include_router(
                create_administration_router(
                    AdministrationService(PostgresAdministrationStore(engine)),
                    lambda account_id: (
                        frozenset(AdminAction)
                        if account_id in administrator_ids
                        else frozenset()
                    ),
                )
            )
        allowed = os.environ.get("RADBARG_PROVIDER_ALLOWED_ORIGINS")
        keyring = os.environ.get("RADBARG_PROVIDER_FERNET_KEYS")
        if allowed or keyring:
            if not allowed or not keyring:
                raise ValueError(
                    "Provider settings require both allowed origins and encryption keys"
                )
            app.include_router(
                create_provider_settings_router(
                    ProviderSettingsService(
                        PostgresProviderSettingsStore(engine),
                        MultiFernet(
                            [Fernet(key.strip()) for key in keyring.split(",")]
                        ),
                        allowed_origins=frozenset(
                            value.strip() for value in allowed.split(",")
                        ),
                    )
                )
            )
    if mode == "accounts":
        mount_frontend(app)
    app.router.on_shutdown.append(engine.dispose)
    return app


def _account_origin(value: str) -> str:
    origin = urlsplit(value)
    if (
        origin.scheme != "https"
        or not origin.hostname
        or origin.username is not None
        or origin.path
        or origin.query
        or origin.fragment
        or value != f"https://{origin.netloc}"
    ):
        raise ValueError("RADBARG_PUBLIC_ORIGIN must be a bare HTTPS origin")
    return value
