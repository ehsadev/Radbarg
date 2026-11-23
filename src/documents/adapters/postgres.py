"""PostgreSQL adapter for document catalog operations."""

from datetime import UTC, datetime, timedelta
from typing import Protocol
from uuid import UUID, uuid4

from sqlalchemy import Engine, delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from documents.adapters.models import DocumentCleanupRow, DocumentRow, IngestionJobRow
from documents.service import DocumentPageResult, DocumentRecord


class PostgresDocumentCatalog:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def _record(self, row: DocumentRow) -> DocumentRecord:
        return DocumentRecord(
            id=row.id,
            original_filename=row.original_filename,
            status=row.status,
            created_at=row.created_at,
        )

    def find_by_digest(self, owner_id: UUID, sha256: str) -> tuple[UUID, str] | None:
        with Session(self._engine) as session:
            row = session.scalar(
                select(DocumentRow).where(
                    DocumentRow.owner_id == owner_id, DocumentRow.sha256 == sha256
                )
            )
            if row is None:
                return None
            return row.id, row.status

    def create_queued(
        self, owner_id: UUID, storage_key: str, filename: str, sha256: str
    ) -> tuple[UUID, str, bool]:
        document_id = uuid4()
        with Session(self._engine) as session, session.begin():
            inserted_id = session.scalar(
                pg_insert(DocumentRow)
                .values(
                    id=document_id,
                    owner_id=owner_id,
                    storage_key=storage_key,
                    original_filename=filename,
                    sha256=sha256,
                    status="queued",
                )
                .on_conflict_do_nothing(constraint="uq_documents_owner_sha256")
                .returning(DocumentRow.id)
            )
            if inserted_id is None:
                existing = session.scalar(
                    select(DocumentRow).where(
                        DocumentRow.owner_id == owner_id,
                        DocumentRow.sha256 == sha256,
                    )
                )
                if existing is None:
                    raise RuntimeError("conflicting document was not found")
                return existing.id, existing.status, False
            session.add(
                IngestionJobRow(
                    id=uuid4(),
                    document_id=document_id,
                    index_revision=1,
                    state="queued",
                    attempt_count=0,
                )
            )
            return document_id, "queued", True

    def list_owned(
        self, owner_id: UUID, limit: int, cursor: tuple[datetime, UUID] | None
    ) -> DocumentPageResult:
        statement = select(DocumentRow).where(DocumentRow.owner_id == owner_id)
        if cursor is not None:
            created_at, document_id = cursor
            statement = statement.where(
                (DocumentRow.created_at < created_at)
                | (
                    (DocumentRow.created_at == created_at)
                    & (DocumentRow.id < document_id)
                )
            )
        statement = statement.order_by(
            DocumentRow.created_at.desc(), DocumentRow.id.desc()
        ).limit(limit + 1)
        with Session(self._engine) as session:
            rows = list(session.scalars(statement))
            records = tuple(self._record(row) for row in rows[:limit])
        return DocumentPageResult(records, len(rows) > limit)

    def get_owned(self, owner_id: UUID, document_id: UUID) -> DocumentRecord | None:
        with Session(self._engine) as session:
            row = session.scalar(
                select(DocumentRow).where(
                    DocumentRow.owner_id == owner_id, DocumentRow.id == document_id
                )
            )
            if row is None:
                return None
            return self._record(row)

    def request_delete(self, owner_id: UUID, document_id: UUID) -> str | None:
        with Session(self._engine) as session, session.begin():
            row = session.scalar(
                select(DocumentRow)
                .where(DocumentRow.owner_id == owner_id, DocumentRow.id == document_id)
                .with_for_update()
            )
            if row is None:
                return None
            if row.status == "deleting":
                cleanup = session.get(DocumentCleanupRow, document_id)
                return cleanup.storage_key if cleanup is not None else None
            row.status = "deleting"
            session.execute(
                delete(IngestionJobRow).where(
                    IngestionJobRow.document_id == document_id
                )
            )
            session.merge(
                DocumentCleanupRow(
                    document_id=document_id,
                    owner_id=owner_id,
                    storage_key=row.storage_key,
                    attempts=0,
                )
            )
            return row.storage_key

    def complete_delete(self, document_id: UUID) -> None:
        with Session(self._engine) as session, session.begin():
            session.execute(
                delete(DocumentCleanupRow).where(
                    DocumentCleanupRow.document_id == document_id
                )
            )
            session.execute(
                delete(DocumentRow).where(
                    DocumentRow.id == document_id, DocumentRow.status == "deleting"
                )
            )

    def fail_delete(self, document_id: UUID, error_code: str) -> None:
        del error_code
        with Session(self._engine) as session, session.begin():
            row = session.get(DocumentCleanupRow, document_id)
            if row is None:
                return
            delay_seconds = min(2 ** min(row.attempts, 12), 3600)
            row.last_error_code = "cleanup_failed"
            row.available_after = datetime.now(UTC) + timedelta(seconds=delay_seconds)

    def pending_deletions(self, limit: int = 100) -> list[tuple[UUID, str]]:
        with Session(self._engine) as session:
            return [
                (row.document_id, row.storage_key)
                for row in session.scalars(
                    select(DocumentCleanupRow)
                    .order_by(
                        DocumentCleanupRow.created_at,
                        DocumentCleanupRow.document_id,
                    )
                    .limit(limit)
                )
            ]


class PostgresDeletionQueue:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def claim(self) -> tuple[UUID, str] | None:
        with Session(self._engine) as session, session.begin():
            row = session.scalar(
                select(DocumentCleanupRow)
                .where(DocumentCleanupRow.available_after <= datetime.now(UTC))
                .order_by(DocumentCleanupRow.created_at, DocumentCleanupRow.document_id)
                .with_for_update(skip_locked=True)
                .limit(1)
            )
            if row is None:
                return None
            row.attempts += 1
            return row.document_id, row.storage_key

    def complete(self, document_id: UUID) -> None:
        catalog = PostgresDocumentCatalog(self._engine)
        catalog.complete_delete(document_id)

    def fail(self, document_id: UUID) -> None:
        catalog = PostgresDocumentCatalog(self._engine)
        catalog.fail_delete(document_id, "cleanup_failed")


class CleanupFilePort(Protocol):
    def delete(self, storage_key: str) -> None: ...


class CleanupVectorPort(Protocol):
    def delete_document(self, document_id: UUID) -> None: ...


class DocumentCleanupWorker:
    def __init__(
        self,
        queue: PostgresDeletionQueue,
        files: CleanupFilePort,
        vectors: CleanupVectorPort,
    ) -> None:
        self._queue = queue
        self._files = files
        self._vectors = vectors

    def run_once(self) -> bool:
        item = self._queue.claim()
        if item is None:
            return False
        document_id, storage_key = item
        try:
            self._vectors.delete_document(document_id)
            self._files.delete(storage_key)
        except Exception:
            self._queue.fail(document_id)
            return False
        else:
            self._queue.complete(document_id)
            return True
