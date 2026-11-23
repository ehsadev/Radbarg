"""Account-scoped encrypted OpenAI-compatible provider settings."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol
from urllib.parse import urlsplit
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken, MultiFernet


class InvalidProviderSettings(ValueError):
    """Provider settings violate the configured account policy."""


@dataclass(frozen=True)
class StoredProviderSettings:
    account_id: UUID
    endpoint_origin: str
    model_id: str
    encrypted_api_key: str = field(repr=False)
    updated_at: datetime | None = None


@dataclass(frozen=True)
class RedactedProviderSettings:
    account_id: UUID
    endpoint_origin: str
    model_id: str
    api_key_configured: bool
    updated_at: datetime | None


@dataclass(frozen=True)
class ProviderSettingsForUse:
    account_id: UUID
    endpoint_origin: str
    model_id: str
    api_key: str = field(repr=False)


class ProviderSettingsStore(Protocol):
    def save(self, settings: StoredProviderSettings) -> StoredProviderSettings: ...

    def get(self, account_id: UUID) -> StoredProviderSettings | None: ...

    def delete(self, account_id: UUID) -> bool: ...


_MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/+-]{0,127}\Z", re.ASCII)


class ProviderSettingsService:
    def __init__(
        self,
        store: ProviderSettingsStore,
        keyring: MultiFernet,
        *,
        allowed_origins: frozenset[str],
    ) -> None:
        self._store = store
        self._keyring = keyring
        try:
            normalized = frozenset(
                _normalize_origin(origin) for origin in allowed_origins
            )
        except ValueError as exc:
            raise ValueError(
                "configured provider origins must be valid HTTPS origins"
            ) from exc
        if not normalized:
            raise ValueError("at least one provider origin must be allowlisted")
        self._allowed_origins = normalized

    def save(
        self,
        account_id: UUID,
        *,
        endpoint_origin: str,
        model_id: str,
        api_key: str,
    ) -> RedactedProviderSettings:
        try:
            origin = _normalize_origin(endpoint_origin)
        except ValueError as exc:
            raise InvalidProviderSettings(
                "provider origin must be a bare HTTPS origin"
            ) from exc
        if origin not in self._allowed_origins:
            raise InvalidProviderSettings("provider origin is not allowed")
        if not _MODEL_ID.fullmatch(model_id):
            raise InvalidProviderSettings("invalid provider model ID")
        if not api_key or len(api_key) > 8192 or not api_key.isprintable():
            raise InvalidProviderSettings("invalid provider API key")
        plaintext = f"{account_id}\0{api_key}".encode()
        encrypted = self._keyring.encrypt(plaintext).decode("ascii")
        stored = self._store.save(
            StoredProviderSettings(account_id, origin, model_id, encrypted)
        )
        return _redact(stored)

    def get_redacted(self, account_id: UUID) -> RedactedProviderSettings | None:
        stored = self._store.get(account_id)
        if stored is not None and stored.account_id != account_id:
            raise InvalidProviderSettings("stored provider account does not match")
        return _redact(stored) if stored is not None else None

    def get_for_use(self, account_id: UUID) -> ProviderSettingsForUse | None:
        """Decrypt only for a trusted server-side provider caller."""
        stored = self._store.get(account_id)
        if stored is None:
            return None
        if stored.account_id != account_id:
            raise InvalidProviderSettings("stored provider account does not match")
        if not _MODEL_ID.fullmatch(stored.model_id):
            raise InvalidProviderSettings("stored provider model ID is invalid")
        origin = _normalize_origin(stored.endpoint_origin)
        if origin not in self._allowed_origins:
            raise InvalidProviderSettings("stored provider origin is no longer allowed")
        try:
            plaintext = self._keyring.decrypt(stored.encrypted_api_key.encode("ascii"))
            bound_account, separator, api_key = plaintext.partition(b"\0")
            decoded_account = UUID(bound_account.decode("ascii"))
            decoded = api_key.decode("utf-8")
        except (InvalidToken, UnicodeDecodeError, UnicodeEncodeError) as exc:
            raise InvalidProviderSettings(
                "stored provider credential is unavailable"
            ) from exc
        except ValueError as exc:
            raise InvalidProviderSettings(
                "stored provider credential is unavailable"
            ) from exc
        if not separator or decoded_account != account_id:
            raise InvalidProviderSettings("stored provider credential is unavailable")
        return ProviderSettingsForUse(
            stored.account_id, origin, stored.model_id, decoded
        )

    def delete(self, account_id: UUID) -> bool:
        return self._store.delete(account_id)


def _redact(stored: StoredProviderSettings) -> RedactedProviderSettings:
    return RedactedProviderSettings(
        stored.account_id,
        stored.endpoint_origin,
        stored.model_id,
        bool(stored.encrypted_api_key),
        stored.updated_at,
    )


def _normalize_origin(value: str) -> str:
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme.lower() != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path not in {"", "/"}
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError
        port = parsed.port
    except ValueError as exc:
        raise ValueError("provider must be a bare HTTPS origin") from exc
    host = parsed.hostname.lower()
    if not host.isascii() or host.endswith("."):
        raise ValueError("provider host must be canonical ASCII")
    if any(char.isspace() for char in host):
        raise ValueError("invalid provider host")
    return f"https://{host}" + (f":{port}" if port not in {None, 443} else "")


def keyring_from_keys(keys: tuple[bytes, ...]) -> MultiFernet:
    """Create an encrypt-primary/decrypt-all keyring from configured Fernet keys."""
    if not keys:
        raise ValueError("at least one Fernet key is required")
    return MultiFernet([Fernet(key) for key in keys])
