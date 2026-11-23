"""Application contracts for the persistent document catalog."""

from enum import StrEnum
from typing import Protocol
from uuid import UUID


class DocumentStatus(StrEnum):
    QUEUED = "queued"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"
    DELETING = "deleting"


class OwnerRegistry(Protocol):
    def ensure_local_owner(self, owner_id: UUID) -> None: ...


def resolve_local_owner(configured_owner_id: str, registry: OwnerRegistry) -> UUID:
    owner_id = UUID(configured_owner_id)
    registry.ensure_local_owner(owner_id)
    return owner_id
