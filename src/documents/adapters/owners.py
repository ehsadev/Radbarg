"""PostgreSQL implementation of the local owner registry."""

from uuid import UUID

from sqlalchemy import Engine, select
from sqlalchemy.dialects.postgresql import insert

from documents.adapters.models import UserRow


class PostgresOwnerRegistry:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def ensure_local_owner(self, owner_id: UUID) -> None:
        subject = f"local:{owner_id}"
        create_owner = (
            insert(UserRow)
            .values(id=owner_id, identity_subject=subject)
            .on_conflict_do_nothing(index_elements=[UserRow.id])
        )
        with self._engine.begin() as connection:
            connection.execute(create_owner)
            stored_subject = connection.scalar(
                select(UserRow.identity_subject).where(UserRow.id == owner_id)
            )
            if stored_subject != subject:
                raise ValueError(
                    "Configured owner ID is already bound to a different identity"
                )
