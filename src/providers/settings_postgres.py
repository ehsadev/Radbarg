"""PostgreSQL adapter for encrypted account provider settings."""

from typing import Any
from uuid import UUID

from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from providers.settings import StoredProviderSettings


class PostgresProviderSettingsStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def save(self, settings: StoredProviderSettings) -> StoredProviderSettings:
        with Session(self._engine) as session, session.begin():
            row = (
                session.execute(
                    text(
                        """INSERT INTO provider_settings
                        (account_id, endpoint_origin, model_id, encrypted_api_key, updated_at)
                        VALUES (:account_id, :endpoint_origin, :model_id, :encrypted_api_key, CURRENT_TIMESTAMP)
                        ON CONFLICT (account_id) DO UPDATE SET
                          endpoint_origin = EXCLUDED.endpoint_origin,
                          model_id = EXCLUDED.model_id,
                          encrypted_api_key = EXCLUDED.encrypted_api_key,
                          updated_at = CURRENT_TIMESTAMP
                        RETURNING account_id, endpoint_origin, model_id,
                                  encrypted_api_key, updated_at"""
                    ),
                    {
                        "account_id": str(settings.account_id),
                        "endpoint_origin": settings.endpoint_origin,
                        "model_id": settings.model_id,
                        "encrypted_api_key": settings.encrypted_api_key,
                    },
                )
                .mappings()
                .one()
            )
        return _stored(row)

    def get(self, account_id: UUID) -> StoredProviderSettings | None:
        with Session(self._engine) as session:
            row = (
                session.execute(
                    text(
                        """SELECT account_id, endpoint_origin, model_id,
                                  encrypted_api_key, updated_at
                        FROM provider_settings WHERE account_id = :account_id"""
                    ),
                    {"account_id": str(account_id)},
                )
                .mappings()
                .one_or_none()
            )
        return _stored(row) if row is not None else None

    def delete(self, account_id: UUID) -> bool:
        with Session(self._engine) as session, session.begin():
            row = session.execute(
                text(
                    "DELETE FROM provider_settings WHERE account_id = :account_id RETURNING account_id"
                ),
                {"account_id": str(account_id)},
            ).one_or_none()
            return row is not None


def _stored(row: Any) -> StoredProviderSettings:
    return StoredProviderSettings(
        account_id=UUID(str(row["account_id"])),
        endpoint_origin=row["endpoint_origin"],
        model_id=row["model_id"],
        encrypted_api_key=row["encrypted_api_key"],
        updated_at=row["updated_at"],
    )
