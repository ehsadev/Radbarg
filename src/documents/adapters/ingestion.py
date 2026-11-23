"""PostgreSQL queue and stored-PDF adapters for the ingestion worker."""

import json
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Protocol
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import Engine, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session
from sqlalchemy.sql import ColumnElement

from documents.adapters.files import LocalFileStore
from documents.adapters.models import DocumentRow, IngestionJobRow
from documents.contracts import DocumentStatus
from ingestion.pdf import ExtractedDocument, PageText, extract_pdf_bytes
from ingestion.worker import AdapterFailure, IndexedChunk, IngestionJob
from ocr.service import ImageTextRecognizer, OcrConfig, OcrError, ocr_pdf_pages
from retrieval.service import StoredSearchHit


class StoredPdfExtractor:
    def __init__(
        self,
        files: LocalFileStore,
        recognizer: ImageTextRecognizer | None = None,
        *,
        ocr_languages: tuple[str, ...] = ("fa", "en"),
        ocr_config: OcrConfig | None = None,
    ) -> None:
        self._files = files
        self._recognizer = recognizer
        self._ocr_languages = ocr_languages
        self._ocr_config = ocr_config or OcrConfig()

    def extract(self, job: IngestionJob) -> ExtractedDocument:
        try:
            data = self._files.read_bytes(job.storage_key)
            document = extract_pdf_bytes(
                data,
                job.filename,
                max_pages=self._ocr_config.max_pages,
                max_text_chars=2_000_000,
                allow_ocr_only=True,
            )
        except OSError as exc:
            raise AdapterFailure(retryable=False) from exc
        pages_to_ocr = tuple(
            page.page_number
            for page in document.skipped_pages
            if page.reason == "ocr_required"
        )
        if not pages_to_ocr or self._recognizer is None:
            return document
        try:
            recognized = ocr_pdf_pages(
                data,
                job.filename,
                pages_to_ocr,
                self._recognizer,
                languages=self._ocr_languages,
                config=self._ocr_config,
            )
        except OcrError as exc:
            raise AdapterFailure(retryable=False) from exc
        recovered = [
            PageText(page.page_number, page.raw_text, "ocr")
            for page in recognized
            if page.raw_text.strip()
        ]
        recovered_numbers = {page.page_number for page in recovered}
        return ExtractedDocument(
            document.document_id,
            document.document_name,
            tuple(
                sorted((*document.pages, *recovered), key=lambda page: page.page_number)
            ),
            tuple(
                page
                for page in document.skipped_pages
                if page.page_number not in recovered_numbers
            ),
        )


class QdrantClientPort(Protocol):
    def upsert(self, collection_name: str, points: list[dict[str, object]]) -> None: ...

    def delete_document(self, collection_name: str, document_id: UUID) -> None: ...


class QdrantRestClient:
    """Small stdlib HTTP adapter for the Qdrant points upsert endpoint."""

    def __init__(
        self, url: str, *, api_key: str | None = None, timeout: float = 10.0
    ) -> None:
        self._url = url.rstrip("/")
        self._api_key = api_key
        self._timeout = timeout

    def upsert(self, collection_name: str, points: list[dict[str, object]]) -> None:
        body = json.dumps({"points": points}, ensure_ascii=False).encode()
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["api-key"] = self._api_key
        request = Request(
            f"{self._url}/collections/{collection_name}/points?wait=true",
            data=body,
            headers=headers,
            method="PUT",
        )
        try:
            with urlopen(request, timeout=self._timeout) as response:
                if response.status not in (200, 202):
                    raise URLError("unexpected Qdrant status")
        except (HTTPError, URLError, TimeoutError, OSError) as exc:
            raise AdapterFailure(retryable=True) from exc

    def ensure_collection(self, collection_name: str, vector_size: int) -> None:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["api-key"] = self._api_key
        request = Request(
            f"{self._url}/collections/{collection_name}",
            data=json.dumps(
                {"vectors": {"size": vector_size, "distance": "Cosine"}}
            ).encode(),
            headers=headers,
            method="PUT",
        )
        try:
            with urlopen(request, timeout=self._timeout) as response:
                if response.status not in (200, 201):
                    raise URLError("unexpected Qdrant status")
        except HTTPError as exc:
            if exc.code == 409:
                return
            raise AdapterFailure(retryable=True) from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise AdapterFailure(retryable=True) from exc

    def delete_document(self, collection_name: str, document_id: UUID) -> None:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["api-key"] = self._api_key
        request = Request(
            f"{self._url}/collections/{collection_name}/points/delete?wait=true",
            data=json.dumps(
                {
                    "filter": {
                        "must": [
                            {"key": "document_id", "match": {"value": str(document_id)}}
                        ]
                    }
                }
            ).encode(),
            headers=headers,
            method="POST",
        )
        try:
            with urlopen(request, timeout=self._timeout) as response:
                if response.status not in (200, 202):
                    raise URLError("unexpected Qdrant status")
        except (HTTPError, URLError, TimeoutError, OSError) as exc:
            raise AdapterFailure(retryable=True) from exc


class PostgresVectorIndex:
    """Write deterministic revision points with server-owned filter metadata."""

    def __init__(
        self,
        client: QdrantClientPort,
        collection_name: str,
        engine: Engine | None = None,
    ) -> None:
        self._client = client
        self._collection_name = collection_name
        self._engine = engine

    def upsert_revision(
        self, job: IngestionJob, chunks: Sequence[IndexedChunk]
    ) -> None:
        points: list[dict[str, object]] = []
        for indexed in chunks:
            chunk = indexed.chunk
            points.append(
                {
                    "id": str(
                        uuid5(
                            NAMESPACE_URL,
                            f"{job.document_id}:{job.index_revision}:{chunk.chunk_id}",
                        )
                    ),
                    "vector": list(indexed.vector),
                    "payload": {
                        "owner_id": str(job.owner_id),
                        "document_id": str(job.document_id),
                        "index_revision": job.index_revision,
                        "chunk_id": chunk.chunk_id,
                        "document_name": chunk.document_name,
                        "page_number": chunk.page_number,
                        "excerpt": chunk.excerpt,
                        "search_text": chunk.search_text,
                        "provenance": chunk.provenance,
                    },
                }
            )
        if self._engine is None:
            self._upsert(points)
            return
        # Serialize index publication with delete's document row lock. A delete
        # either follows this complete upsert and removes it, or marks the row
        # first and makes this stale worker unable to publish anything.
        with Session(self._engine) as session, session.begin():
            document = session.scalar(
                select(DocumentRow)
                .where(
                    DocumentRow.id == job.document_id,
                    DocumentRow.owner_id == job.owner_id,
                    DocumentRow.status == DocumentStatus.PROCESSING.value,
                )
                .with_for_update()
            )
            if document is None:
                raise AdapterFailure(retryable=False)
            self._upsert(points)

    def _upsert(self, points: list[dict[str, object]]) -> None:
        try:
            self._client.upsert(self._collection_name, points)
        except Exception as exc:
            raise AdapterFailure(retryable=True) from exc

    def delete_document(self, document_id: UUID) -> None:
        self._client.delete_document(self._collection_name, document_id)


class QdrantSearchIndex:
    """Search Qdrant using owner and PostgreSQL-ready document filters."""

    def __init__(
        self,
        engine: Engine,
        url: str,
        collection_name: str,
        *,
        api_key: str | None = None,
    ) -> None:
        self._engine = engine
        self._url = url.rstrip("/")
        self._collection_name = collection_name
        self._api_key = api_key

    def delete_document(self, document_id: UUID) -> None:
        QdrantRestClient(self._url, api_key=self._api_key).delete_document(
            self._collection_name, document_id
        )

    def search_ready(
        self, owner_id: str, query_vector: Sequence[float], top_k: int
    ) -> Sequence[StoredSearchHit]:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["api-key"] = self._api_key
        ready_revisions = self._ready_document_revisions(owner_id)
        if not ready_revisions:
            return []
        ready_filter: dict[str, object] = {
            "must": [
                {"key": "owner_id", "match": {"value": owner_id}},
            ],
            "should": [
                {
                    "must": [
                        {"key": "document_id", "match": {"value": document_id}},
                        {"key": "index_revision", "match": {"value": revision}},
                    ]
                }
                for document_id, revision in ready_revisions
            ],
        }
        request = Request(
            f"{self._url}/collections/{self._collection_name}/points/query",
            data=json.dumps(
                {
                    "query": list(query_vector),
                    "filter": ready_filter,
                    "limit": top_k,
                    "with_payload": True,
                }
            ).encode(),
            headers=headers,
            method="POST",
        )
        try:
            with urlopen(request, timeout=10) as response:
                data = json.loads(response.read())
            points = data["result"].get("points", [])
            still_ready_revisions = set(self._ready_document_revisions(owner_id))
            hits: list[StoredSearchHit] = []
            for point in points:
                payload = point["payload"]
                if (
                    payload.get("owner_id") != owner_id
                    or (
                        str(payload.get("document_id")),
                        int(payload.get("index_revision", 0)),
                    )
                    not in still_ready_revisions
                ):
                    continue
                hits.append(
                    StoredSearchHit(
                        chunk_id=str(payload["chunk_id"]),
                        document_id=str(payload["document_id"]),
                        document_name=str(payload["document_name"]),
                        page_number=int(payload["page_number"]),
                        excerpt=str(payload["excerpt"]),
                        score=float(point["score"]),
                        provenance=str(payload.get("provenance", "native")),
                    )
                )
            return hits
        except (
            HTTPError,
            URLError,
            TimeoutError,
            OSError,
            ValueError,
            KeyError,
            TypeError,
        ) as exc:
            raise AdapterFailure(retryable=True) from exc

    def _ready_document_revisions(self, owner_id: str) -> list[tuple[str, int]]:
        try:
            parsed_owner_id = UUID(owner_id)
        except ValueError as exc:
            raise AdapterFailure(retryable=False) from exc
        with Session(self._engine) as session:
            rows = session.execute(
                select(DocumentRow.id, DocumentRow.ready_index_revision).where(
                    DocumentRow.owner_id == parsed_owner_id,
                    DocumentRow.status == DocumentStatus.READY.value,
                    DocumentRow.ready_index_revision.is_not(None),
                )
            )
            return [
                (str(document_id), int(revision))
                for document_id, revision in rows
                if revision is not None
            ]


class PostgresIngestionQueue:
    """Lease one job at a time and fence acknowledgements by claim attempt."""

    def __init__(
        self,
        engine: Engine,
        *,
        lease_duration: timedelta = timedelta(minutes=30),
        max_attempts: int = 5,
    ) -> None:
        if lease_duration <= timedelta(0) or max_attempts < 1:
            raise ValueError("lease duration and maximum attempts must be positive")
        self._engine = engine
        self._lease_duration = lease_duration
        self._max_attempts = max_attempts

    def claim(self) -> IngestionJob | None:
        now = datetime.now(UTC)
        with Session(self._engine) as session, session.begin():
            exhausted_document_ids = list(
                session.scalars(
                    select(IngestionJobRow.document_id).where(
                        IngestionJobRow.state == "processing",
                        IngestionJobRow.attempt_count >= self._max_attempts,
                        IngestionJobRow.lease_expires_at.is_not(None),
                        IngestionJobRow.lease_expires_at <= now,
                    )
                )
            )
            if exhausted_document_ids:
                for document_id in exhausted_document_ids:
                    document = session.scalar(
                        select(DocumentRow)
                        .where(
                            DocumentRow.id == document_id,
                            DocumentRow.status == DocumentStatus.PROCESSING.value,
                        )
                        .with_for_update(skip_locked=True)
                    )
                    if document is None:
                        continue
                    job = session.scalar(
                        select(IngestionJobRow)
                        .where(
                            IngestionJobRow.document_id == document_id,
                            IngestionJobRow.state == "processing",
                            IngestionJobRow.attempt_count >= self._max_attempts,
                            IngestionJobRow.lease_expires_at <= now,
                        )
                        .with_for_update(skip_locked=True)
                    )
                    if job is None:
                        continue
                    job.state = "failed"
                    job.lease_expires_at = None
                    job.last_error_code = "attempts_exhausted"
                    document.status = DocumentStatus.FAILED.value
                    document.updated_at = now
            lease_expired: ColumnElement[bool] = (
                IngestionJobRow.lease_expires_at.is_not(None)
                & (IngestionJobRow.lease_expires_at <= now)
            )
            statement = (
                select(IngestionJobRow, DocumentRow)
                .join(DocumentRow, DocumentRow.id == IngestionJobRow.document_id)
                .where(
                    DocumentRow.status != DocumentStatus.READY.value,
                    DocumentRow.status != DocumentStatus.DELETING.value,
                    IngestionJobRow.attempt_count < self._max_attempts,
                    (IngestionJobRow.state == "queued")
                    | ((IngestionJobRow.state == "processing") & lease_expired),
                )
                .order_by(DocumentRow.id, IngestionJobRow.id)
                .with_for_update(of=DocumentRow, skip_locked=True)
                .limit(1)
            )
            pair = session.execute(statement).first()
            if pair is None:
                return None
            candidate, document = pair
            job_row = session.scalar(
                select(IngestionJobRow)
                .where(
                    IngestionJobRow.id == candidate.id,
                    IngestionJobRow.attempt_count < self._max_attempts,
                    (IngestionJobRow.state == "queued")
                    | ((IngestionJobRow.state == "processing") & lease_expired),
                )
                .with_for_update(skip_locked=True)
            )
            if job_row is None:
                return None
            if document.status == "ready":
                job_row.state = "succeeded"
                job_row.lease_expires_at = None
                return None
            job_row.state = "processing"
            job_row.attempt_count += 1
            job_row.lease_expires_at = now + self._lease_duration
            job_row.last_error_code = None
            document.status = "processing"
            return IngestionJob(
                id=job_row.id,
                document_id=document.id,
                owner_id=document.owner_id,
                storage_key=document.storage_key,
                filename=document.original_filename,
                index_revision=job_row.index_revision,
                attempt_count=job_row.attempt_count,
            )

    def mark_ready(self, job: IngestionJob) -> None:
        with Session(self._engine) as session, session.begin():
            document = session.scalar(
                select(DocumentRow)
                .where(
                    DocumentRow.id == job.document_id,
                    DocumentRow.owner_id == job.owner_id,
                    DocumentRow.status == DocumentStatus.PROCESSING.value,
                )
                .with_for_update()
            )
            if document is None:
                raise AdapterFailure(retryable=False)
            result = session.execute(
                update(IngestionJobRow)
                .where(
                    IngestionJobRow.id == job.id,
                    IngestionJobRow.state == "processing",
                    IngestionJobRow.attempt_count == job.attempt_count,
                    IngestionJobRow.lease_expires_at > datetime.now(UTC),
                )
                .values(state="succeeded", lease_expires_at=None, last_error_code=None)
            )
            if not isinstance(result, CursorResult) or result.rowcount != 1:
                raise AdapterFailure(retryable=True)
            document.status = DocumentStatus.READY.value
            document.ready_index_revision = job.index_revision
            document.updated_at = datetime.now(UTC)

    def report_failure(
        self, job: IngestionJob, error_code: str, *, retryable: bool
    ) -> None:
        allowed_codes = {
            "unreadable_pdf",
            "invalid_pdf",
            "encrypted_pdf",
            "empty_pdf",
            "ocr_required",
            "pdf_limit",
            "no_chunks",
            "invalid_vectors",
            "adapter_failed",
            "worker_failed",
            "page_quota_exceeded",
        }
        safe_code = error_code if error_code in allowed_codes else "worker_failed"
        should_retry = retryable and job.attempt_count < self._max_attempts
        next_state = "queued" if should_retry else "failed"
        with Session(self._engine) as session, session.begin():
            document = session.scalar(
                select(DocumentRow)
                .where(
                    DocumentRow.id == job.document_id,
                    DocumentRow.owner_id == job.owner_id,
                    DocumentRow.status == DocumentStatus.PROCESSING.value,
                )
                .with_for_update()
            )
            if document is None:
                return
            result = session.execute(
                update(IngestionJobRow)
                .where(
                    IngestionJobRow.id == job.id,
                    IngestionJobRow.state == "processing",
                    IngestionJobRow.attempt_count == job.attempt_count,
                    IngestionJobRow.lease_expires_at > datetime.now(UTC),
                )
                .values(
                    state=next_state,
                    lease_expires_at=None,
                    last_error_code=safe_code,
                )
            )
            if not isinstance(result, CursorResult) or result.rowcount != 1:
                return
            document.status = "queued" if should_retry else "failed"
            document.updated_at = datetime.now(UTC)
