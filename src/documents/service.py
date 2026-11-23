"""Application service for owner-scoped document registration."""

from dataclasses import dataclass
from datetime import datetime
from typing import BinaryIO, Protocol
from uuid import UUID


@dataclass(frozen=True)
class DocumentRecord:
    """Persistence-neutral document view returned by the catalog port."""

    id: UUID
    original_filename: str
    status: str
    created_at: datetime


@dataclass(frozen=True)
class DocumentPageResult:
    documents: tuple[DocumentRecord, ...]
    has_more: bool


class DocumentCatalog(Protocol):
    def find_by_digest(
        self, owner_id: UUID, sha256: str
    ) -> tuple[UUID, str] | None: ...

    def create_queued(
        self, owner_id: UUID, storage_key: str, filename: str, sha256: str
    ) -> tuple[UUID, str, bool]: ...

    def list_owned(
        self, owner_id: UUID, limit: int, cursor: tuple[datetime, UUID] | None
    ) -> DocumentPageResult: ...

    def get_owned(self, owner_id: UUID, document_id: UUID) -> DocumentRecord | None: ...


class FileStore(Protocol):
    def put_stream(self, content: BinaryIO, max_bytes: int) -> tuple[str, str]: ...

    def delete(self, storage_key: str) -> None: ...


class DeletionPort(Protocol):
    def request_delete(self, owner_id: UUID, document_id: UUID) -> str | None: ...

    def complete_delete(self, document_id: UUID) -> None: ...

    def fail_delete(self, document_id: UUID, error_code: str) -> None: ...


class VectorDeletionPort(Protocol):
    def delete_document(self, document_id: UUID) -> None: ...


@dataclass(frozen=True)
class RegisteredDocument:
    document_id: UUID
    status: str
    created: bool


class UploadTooLarge(ValueError):
    """Uploaded content exceeded its configured byte limit."""


class DocumentService:
    def __init__(self, catalog: DocumentCatalog, files: FileStore) -> None:
        self._catalog = catalog
        self._files = files

    def register(
        self, owner_id: UUID, filename: str, content: BinaryIO, max_bytes: int
    ) -> RegisteredDocument:
        storage_key, digest = self._files.put_stream(content, max_bytes)
        try:
            existing = self._catalog.find_by_digest(owner_id, digest)
            if existing is not None:
                self._files.delete(storage_key)
                return RegisteredDocument(existing[0], existing[1], False)
            document_id, document_status, created = self._catalog.create_queued(
                owner_id, storage_key, filename, digest
            )
        except Exception:
            self._files.delete(storage_key)
            raise
        if not created:
            self._files.delete(storage_key)
        return RegisteredDocument(document_id, document_status, created)

    def list_owned(
        self, owner_id: UUID, limit: int, cursor: tuple[datetime, UUID] | None
    ) -> DocumentPageResult:
        return self._catalog.list_owned(owner_id, limit, cursor)

    def get_owned(self, owner_id: UUID, document_id: UUID) -> DocumentRecord | None:
        return self._catalog.get_owned(owner_id, document_id)


class DocumentDeletionService:
    """Hide a document immediately, then retry its external resource cleanup."""

    def __init__(
        self, catalog: DeletionPort, files: FileStore, vectors: VectorDeletionPort
    ) -> None:
        self._catalog = catalog
        self._files = files
        self._vectors = vectors

    def delete(self, owner_id: UUID, document_id: UUID) -> bool:
        storage_key = self._catalog.request_delete(owner_id, document_id)
        if storage_key is None:
            return False
        try:
            self._vectors.delete_document(document_id)
            self._files.delete(storage_key)
        except Exception:
            self._catalog.fail_delete(document_id, "cleanup_failed")
            return True
        self._catalog.complete_delete(document_id)
        return True
