"""Opt-in integration checks for real PostgreSQL document registration."""

import os
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from io import BytesIO
from pathlib import Path
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, create_engine, delete, func, select
from sqlalchemy.orm import Session

from answers.application import SourcePassage
from conversations.adapters import PostgresConversationRepository
from conversations.service import AnswerTurn
from documents.adapters.files import LocalFileStore
from documents.adapters.ingestion import (
    PostgresIngestionQueue,
    PostgresVectorIndex,
    StoredPdfExtractor,
)
from documents.adapters.models import (
    ConversationRow,
    DocumentCleanupRow,
    DocumentRow,
    IngestionJobRow,
    UserRow,
)
from documents.adapters.owners import PostgresOwnerRegistry
from documents.adapters.postgres import (
    DocumentCleanupWorker,
    PostgresDeletionQueue,
    PostgresDocumentCatalog,
)
from documents.service import (
    DocumentDeletionService,
    DocumentPageResult,
    DocumentRecord,
    DocumentService,
)
from ingestion.worker import IngestionWorker


class FakeEmbedder:
    def count_passage_tokens(self, text: str) -> int:
        return len(text.split())

    def embed_passages(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        return tuple((1.0, 0.0) for _ in texts)


class RecordingVectorClient:
    def __init__(self) -> None:
        self.points: list[dict[str, object]] = []
        self.deleted_documents: list[UUID] = []

    def upsert(self, collection_name: str, points: list[dict[str, object]]) -> None:
        assert collection_name == "test_chunks"
        self.points.extend(points)

    def delete_document(self, collection_name: str, document_id: UUID) -> None:
        del collection_name
        self.deleted_documents.append(document_id)


DATABASE_URL = os.environ.get("RADBARG_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set RADBARG_TEST_DATABASE_URL to a disposable migrated PostgreSQL database",
)


class BarrierCatalog:
    """Force concurrent registrations past the digest lookup together."""

    def __init__(self, catalog: PostgresDocumentCatalog, barrier: Barrier) -> None:
        self._catalog = catalog
        self._barrier = barrier

    def find_by_digest(self, owner_id: UUID, sha256: str) -> tuple[UUID, str] | None:
        result = self._catalog.find_by_digest(owner_id, sha256)
        self._barrier.wait(timeout=10)
        return result

    def create_queued(
        self, owner_id: UUID, storage_key: str, filename: str, sha256: str
    ) -> tuple[UUID, str, bool]:
        return self._catalog.create_queued(owner_id, storage_key, filename, sha256)

    def list_owned(
        self, owner_id: UUID, limit: int, cursor: tuple[datetime, UUID] | None
    ) -> DocumentPageResult:
        return self._catalog.list_owned(owner_id, limit, cursor)

    def get_owned(self, owner_id: UUID, document_id: UUID) -> DocumentRecord | None:
        return self._catalog.get_owned(owner_id, document_id)


def test_concurrent_duplicate_upload_creates_one_document_and_job(
    tmp_path: Path,
) -> None:
    assert DATABASE_URL is not None
    engine: Engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    owner_id = uuid4()
    content = b"%PDF-1.7\nconcurrent integration sample"
    files_root = tmp_path / "documents"

    try:
        PostgresOwnerRegistry(engine).ensure_local_owner(owner_id)
        postgres_catalog = PostgresDocumentCatalog(engine)
        service = DocumentService(
            BarrierCatalog(postgres_catalog, Barrier(2)),
            LocalFileStore(files_root),
        )
        with ThreadPoolExecutor(max_workers=2) as worker:
            results = list(
                worker.map(
                    lambda _: service.register(
                        owner_id, "same.pdf", BytesIO(content), len(content) + 1
                    ),
                    range(2),
                )
            )

        assert len({result.document_id for result in results}) == 1
        assert sorted(result.created for result in results) == [False, True]
        document_id = results[0].document_id
        persisted = postgres_catalog.get_owned(owner_id, document_id)
        assert persisted is not None
        assert persisted.status == "queued"
        assert len(list(files_root.iterdir())) == 1

        with Session(engine) as session:
            document_count = session.scalar(
                select(func.count())
                .select_from(DocumentRow)
                .where(DocumentRow.owner_id == owner_id)
            )
            job_count = session.scalar(
                select(func.count())
                .select_from(IngestionJobRow)
                .where(IngestionJobRow.document_id == document_id)
            )
        assert document_count == 1
        assert job_count == 1
    finally:
        with Session(engine) as session, session.begin():
            document_ids = select(DocumentRow.id).where(
                DocumentRow.owner_id == owner_id
            )
            session.execute(
                delete(IngestionJobRow).where(
                    IngestionJobRow.document_id.in_(document_ids)
                )
            )
            session.execute(delete(DocumentRow).where(DocumentRow.owner_id == owner_id))
            session.execute(delete(UserRow).where(UserRow.id == owner_id))
        engine.dispose()


def test_ingestion_job_indexes_then_marks_document_ready(tmp_path: Path) -> None:
    assert DATABASE_URL is not None
    engine: Engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    owner_id = uuid4()
    content = make_text_pdf("This document supports persistent ingestion testing.")
    root = tmp_path / "files"
    client = RecordingVectorClient()

    try:
        PostgresOwnerRegistry(engine).ensure_local_owner(owner_id)
        service = DocumentService(PostgresDocumentCatalog(engine), LocalFileStore(root))
        registered = service.register(
            owner_id, "integration.pdf", BytesIO(content), len(content) + 1
        )
        worker = IngestionWorker(
            PostgresIngestionQueue(engine),
            StoredPdfExtractor(LocalFileStore(root)),
            FakeEmbedder(),
            PostgresVectorIndex(client, "test_chunks"),
        )

        assert worker.run_once() is True
        assert worker.run_once() is False
        document = PostgresDocumentCatalog(engine).get_owned(
            owner_id, registered.document_id
        )
        assert document is not None and document.status == "ready"
        assert len(client.points) >= 1
        payload = client.points[0]["payload"]
        assert isinstance(payload, dict)
        assert payload["owner_id"] == str(owner_id)
        assert payload["document_id"] == str(registered.document_id)
        assert payload["page_number"] == 1
        with Session(engine) as session:
            job = session.scalar(
                select(IngestionJobRow).where(
                    IngestionJobRow.document_id == registered.document_id
                )
            )
            assert job is not None and job.state == "succeeded"
            assert job.attempt_count == 1
            assert job.lease_expires_at is None
    finally:
        with Session(engine) as session, session.begin():
            document_ids = select(DocumentRow.id).where(
                DocumentRow.owner_id == owner_id
            )
            session.execute(
                delete(IngestionJobRow).where(
                    IngestionJobRow.document_id.in_(document_ids)
                )
            )
            session.execute(delete(DocumentRow).where(DocumentRow.owner_id == owner_id))
            session.execute(delete(UserRow).where(UserRow.id == owner_id))
        engine.dispose()


def test_delete_hides_document_and_retries_cleanup(tmp_path: Path) -> None:
    assert DATABASE_URL is not None
    engine: Engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    owner_id = uuid4()
    content = make_text_pdf("deletion test source")
    root = tmp_path / "files"
    client = RecordingVectorClient()

    class FailingFileStore(LocalFileStore):
        fail_once = True

        def delete(self, storage_key: str) -> None:
            if self.fail_once:
                self.fail_once = False
                raise OSError("simulated storage outage")
            super().delete(storage_key)

    try:
        PostgresOwnerRegistry(engine).ensure_local_owner(owner_id)
        files = FailingFileStore(root)
        registered = DocumentService(PostgresDocumentCatalog(engine), files).register(
            owner_id, "delete.pdf", BytesIO(content), len(content) + 1
        )
        catalog = PostgresDocumentCatalog(engine)
        deletion = DocumentDeletionService(
            catalog, files, PostgresVectorIndex(client, "test_chunks")
        )

        assert deletion.delete(owner_id, registered.document_id) is True
        hidden = catalog.get_owned(owner_id, registered.document_id)
        assert hidden is not None and hidden.status == "deleting"
        assert len(catalog.pending_deletions()) == 1

        with Session(engine) as session, session.begin():
            cleanup = session.get(DocumentCleanupRow, registered.document_id)
            assert cleanup is not None
            assert cleanup.available_after > datetime.now().astimezone()
            cleanup.available_after = datetime.now().astimezone()

        worker = DocumentCleanupWorker(
            PostgresDeletionQueue(engine),
            files,
            PostgresVectorIndex(client, "test_chunks"),
        )
        assert worker.run_once() is True
        assert catalog.get_owned(owner_id, registered.document_id) is None
        assert catalog.pending_deletions() == []
        assert client.deleted_documents == [
            registered.document_id,
            registered.document_id,
        ]
    finally:
        with Session(engine) as session, session.begin():
            session.execute(
                delete(IngestionJobRow).where(
                    IngestionJobRow.document_id.in_(
                        select(DocumentRow.id).where(DocumentRow.owner_id == owner_id)
                    )
                )
            )
            session.execute(
                delete(DocumentCleanupRow).where(
                    DocumentCleanupRow.owner_id == owner_id
                )
            )
            session.execute(delete(DocumentRow).where(DocumentRow.owner_id == owner_id))
            session.execute(delete(UserRow).where(UserRow.id == owner_id))
        engine.dispose()


def test_conversation_owner_isolation_and_deleted_citation_history(
    tmp_path: Path,
) -> None:
    assert DATABASE_URL is not None
    engine: Engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    owner_id = uuid4()
    other_owner = uuid4()
    content = make_text_pdf("citation retention source")
    root = tmp_path / "files"
    client = RecordingVectorClient()
    repository = PostgresConversationRepository(engine)

    class FailingOnceFileStore(LocalFileStore):
        fail_once = True

        def delete(self, storage_key: str) -> None:
            if self.fail_once:
                self.fail_once = False
                raise OSError("simulated cleanup outage")
            super().delete(storage_key)

    try:
        registry = PostgresOwnerRegistry(engine)
        registry.ensure_local_owner(owner_id)
        registry.ensure_local_owner(other_owner)
        files = FailingOnceFileStore(root)
        document = DocumentService(PostgresDocumentCatalog(engine), files).register(
            owner_id, "source.pdf", BytesIO(content), len(content) + 1
        )
        with Session(engine) as session, session.begin():
            row = session.get(DocumentRow, document.document_id)
            assert row is not None
            row.status = "ready"

        conversation = repository.create(owner_id, "test")
        assert repository.get_messages(other_owner, conversation.id, 10) is None
        source = SourcePassage(
            chunk_id="chunk-1",
            document_id=str(document.document_id),
            document_name="source.pdf",
            page_number=1,
            excerpt="citation excerpt",
        )
        repository.append_turn(
            owner_id,
            conversation.id,
            "Question",
            AnswerTurn("Grounded answer", "complete", (source,)),
        )
        history = repository.get_messages(owner_id, conversation.id, 10)
        assert history is not None
        assert [message.role for message in history] == ["user", "assistant"]
        assert history[1].citations == (source,)
        assert history[1].citations_available == (True,)

        deletion = DocumentDeletionService(
            PostgresDocumentCatalog(engine),
            files,
            PostgresVectorIndex(client, "test_chunks"),
        )
        assert deletion.delete(owner_id, document.document_id)
        pending_history = repository.get_messages(owner_id, conversation.id, 10)
        assert pending_history is not None
        assert pending_history[1].citations == (source,)
        assert pending_history[1].citations_available == (False,)

        cleanup_worker = DocumentCleanupWorker(
            PostgresDeletionQueue(engine),
            files,
            PostgresVectorIndex(client, "test_chunks"),
        )
        with Session(engine) as session, session.begin():
            cleanup = session.get(DocumentCleanupRow, document.document_id)
            assert cleanup is not None
            cleanup.available_after = datetime.now().astimezone()
        assert cleanup_worker.run_once()
        history_after_delete = repository.get_messages(owner_id, conversation.id, 10)
        assert history_after_delete is not None
        assert history_after_delete[1].citations == (source,)
        assert history_after_delete[1].citations_available == (False,)
    finally:
        with Session(engine) as session, session.begin():
            session.execute(
                delete(IngestionJobRow).where(
                    IngestionJobRow.document_id.in_(
                        select(DocumentRow.id).where(DocumentRow.owner_id == owner_id)
                    )
                )
            )
            session.execute(
                delete(DocumentCleanupRow).where(
                    DocumentCleanupRow.owner_id.in_([owner_id, other_owner])
                )
            )
            session.execute(
                delete(DocumentRow).where(
                    DocumentRow.owner_id.in_([owner_id, other_owner])
                )
            )
            session.execute(
                delete(ConversationRow).where(
                    ConversationRow.owner_id.in_([owner_id, other_owner])
                )
            )
            session.execute(
                delete(UserRow).where(UserRow.id.in_([owner_id, other_owner]))
            )
        engine.dispose()


def make_text_pdf(text: str) -> bytes:
    import pymupdf

    pdf = pymupdf.open()  # type: ignore[no-untyped-call]
    page = pdf.new_page()
    page.insert_text((72, 72), text)
    content = pdf.tobytes()  # type: ignore[no-untyped-call]
    pdf.close()  # type: ignore[no-untyped-call]
    return bytes(content)
