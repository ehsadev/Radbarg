from dataclasses import replace
from uuid import UUID

import pytest
from cryptography.fernet import Fernet, MultiFernet
from sqlalchemy import create_engine, text

from providers.settings import (
    InvalidProviderSettings,
    ProviderSettingsService,
    ProviderSettingsStore,
    StoredProviderSettings,
    keyring_from_keys,
)
from providers.settings_postgres import PostgresProviderSettingsStore


class MemorySettingsStore:
    def __init__(self) -> None:
        self.rows: dict[UUID, StoredProviderSettings] = {}

    def save(self, settings: StoredProviderSettings) -> StoredProviderSettings:
        self.rows[settings.account_id] = settings
        return settings

    def get(self, account_id: UUID) -> StoredProviderSettings | None:
        return self.rows.get(account_id)

    def delete(self, account_id: UUID) -> bool:
        return self.rows.pop(account_id, None) is not None


def service(
    store: ProviderSettingsStore | None = None, keyring: MultiFernet | None = None
) -> ProviderSettingsService:
    return ProviderSettingsService(
        store if store is not None else MemorySettingsStore(),
        keyring if keyring is not None else keyring_from_keys((Fernet.generate_key(),)),
        allowed_origins=frozenset(
            {"https://api.example.test", "https://edge.test:8443"}
        ),
    )


def test_settings_encrypt_secret_and_return_redacted_account_scoped_view() -> None:
    store = MemorySettingsStore()
    settings = service(store)
    account_id = UUID(int=1)
    other_account = UUID(int=2)

    redacted = settings.save(
        account_id,
        endpoint_origin="HTTPS://API.EXAMPLE.TEST:443/",
        model_id="vendor/chat-model",
        api_key="sk-private-provider-token",
    )

    assert redacted.endpoint_origin == "https://api.example.test"
    assert redacted.api_key_configured
    assert "sk-private-provider-token" not in repr(redacted)
    assert "sk-private-provider-token" not in repr(store.rows[account_id])
    assert store.rows[account_id].encrypted_api_key != "sk-private-provider-token"
    assert settings.get_redacted(other_account) is None
    assert settings.get_for_use(other_account) is None
    resolved = settings.get_for_use(account_id)
    assert resolved is not None
    assert resolved.api_key == "sk-private-provider-token"
    assert "sk-private-provider-token" not in repr(resolved)


@pytest.mark.parametrize(
    "origin",
    (
        "http://api.example.test",
        "https://unlisted.example.test",
        "https://api.example.test/v1",
        "https://user:pass@api.example.test",
        "https://api.example.test?query=1",
        "https://api.example.test#fragment",
    ),
)
def test_settings_reject_non_allowlisted_or_non_origin_urls(origin: str) -> None:
    with pytest.raises(InvalidProviderSettings):
        service().save(
            UUID(int=1), endpoint_origin=origin, model_id="model", api_key="token"
        )


def test_settings_validate_model_and_secret_inputs() -> None:
    settings = service()
    for model_id, key in (
        ("model with spaces", "token"),
        ("model", ""),
        ("model", "x\ny"),
    ):
        with pytest.raises(InvalidProviderSettings):
            settings.save(
                UUID(int=1),
                endpoint_origin="https://api.example.test",
                model_id=model_id,
                api_key=key,
            )


def test_multifernet_rotates_encryption_but_reads_old_ciphertext() -> None:
    old_key = Fernet.generate_key()
    new_key = Fernet.generate_key()
    store = MemorySettingsStore()
    old_settings = service(store, keyring_from_keys((old_key,)))
    account_id = UUID(int=3)
    old_settings.save(
        account_id,
        endpoint_origin="https://api.example.test",
        model_id="chat",
        api_key="old-key-secret",
    )

    rotated = service(store, keyring_from_keys((new_key, old_key)))
    resolved = rotated.get_for_use(account_id)
    assert resolved is not None
    assert resolved.api_key == "old-key-secret"
    rotated.save(
        account_id,
        endpoint_origin="https://edge.test:8443",
        model_id="chat-v2",
        api_key="new-key-secret",
    )
    decrypted = Fernet(new_key).decrypt(
        store.rows[account_id].encrypted_api_key.encode()
    )
    assert decrypted == f"{account_id}\0new-key-secret".encode()


def test_decryption_binds_ciphertext_to_account_and_rechecks_allowlist() -> None:
    store = MemorySettingsStore()
    configured = service(store)
    first, second = UUID(int=5), UUID(int=6)
    configured.save(
        first,
        endpoint_origin="https://api.example.test",
        model_id="model",
        api_key="account-secret",
    )
    encrypted = store.rows[first].encrypted_api_key
    store.rows[second] = store.rows[first]
    with pytest.raises(InvalidProviderSettings):
        configured.get_for_use(second)

    store.rows[first] = replace(
        store.rows[first], endpoint_origin="https://retired.test"
    )
    with pytest.raises(InvalidProviderSettings, match="no longer allowed"):
        configured.get_for_use(first)
    store.rows[first] = replace(
        store.rows[first],
        endpoint_origin="https://api.example.test",
        encrypted_api_key=encrypted,
    )
    resolved = configured.get_for_use(first)
    assert resolved is not None
    assert resolved.api_key == "account-secret"


def test_postgres_adapter_upserts_and_deletes_settings() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    with engine.begin() as connection:
        connection.execute(
            text(
                """CREATE TABLE provider_settings (
                account_id TEXT PRIMARY KEY, endpoint_origin TEXT NOT NULL,
                model_id TEXT NOT NULL, encrypted_api_key TEXT NOT NULL,
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP)"""
            )
        )
    store = PostgresProviderSettingsStore(engine)
    configured = service(store)
    account_id = UUID(int=4)

    configured.save(
        account_id,
        endpoint_origin="https://api.example.test",
        model_id="first",
        api_key="secret-one",
    )
    configured.save(
        account_id,
        endpoint_origin="https://edge.test:8443",
        model_id="second",
        api_key="secret-two",
    )
    loaded = configured.get_for_use(account_id)
    assert loaded is not None
    assert (loaded.model_id, loaded.api_key) == ("second", "secret-two")
    with engine.connect() as connection:
        ciphertext = connection.execute(
            text("SELECT encrypted_api_key FROM provider_settings")
        ).scalar_one()
    assert ciphertext != "secret-two"
    assert configured.delete(account_id)
    assert not configured.delete(account_id)
    assert configured.get_redacted(account_id) is None
    engine.dispose()


def test_service_requires_valid_keyring_and_nonempty_allowlist() -> None:
    store = MemorySettingsStore()
    with pytest.raises(ValueError):
        keyring_from_keys(())
    with pytest.raises(ValueError):
        ProviderSettingsService(
            store,
            MultiFernet([Fernet(Fernet.generate_key())]),
            allowed_origins=frozenset(),
        )
    with pytest.raises(ValueError):
        ProviderSettingsService(
            store,
            MultiFernet([Fernet(Fernet.generate_key())]),
            allowed_origins=frozenset({"http://insecure.example.test"}),
        )
