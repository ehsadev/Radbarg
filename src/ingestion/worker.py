"""Framework-free orchestration for retryable document ingestion."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from ingestion.chunks import Chunk, chunk_document
from ingestion.pdf import ExtractedDocument, PdfError


@dataclass(frozen=True)
class IngestionJob:
    """Immutable queue claim aligned with the persisted ingestion job."""

    id: UUID
    document_id: UUID
    owner_id: UUID
    storage_key: str
    filename: str
    index_revision: int
    attempt_count: int


@dataclass(frozen=True)
class IndexedChunk:
    chunk: Chunk
    vector: tuple[float, ...]


class QueuePort(Protocol):
    def claim(self) -> IngestionJob | None: ...

    def mark_ready(self, job: IngestionJob) -> None: ...

    def report_failure(
        self, job: IngestionJob, error_code: str, *, retryable: bool
    ) -> None: ...


class ExtractionPort(Protocol):
    def extract(self, job: IngestionJob) -> ExtractedDocument: ...


class EmbeddingPort(Protocol):
    def count_passage_tokens(self, text: str) -> int: ...

    def embed_passages(self, texts: Sequence[str]) -> Sequence[Sequence[float]]: ...


class RevisionIndexPort(Protocol):
    def upsert_revision(
        self, job: IngestionJob, chunks: Sequence[IndexedChunk]
    ) -> None: ...


class AdapterFailure(Exception):
    """An adapter failure with explicit retryability; message is never persisted."""

    def __init__(self, *, retryable: bool) -> None:
        super().__init__("adapter operation failed")
        self.retryable = retryable


_PDF_CODES = {
    "unreadable_file": "unreadable_pdf",
    "invalid_pdf": "invalid_pdf",
    "encrypted_pdf": "encrypted_pdf",
    "empty_pdf": "empty_pdf",
    "ocr_required": "ocr_required",
    "page_limit": "pdf_limit",
    "extracted_text_limit": "pdf_limit",
}


class IngestionWorker:
    def __init__(
        self,
        queue: QueuePort,
        extractor: ExtractionPort,
        embedder: EmbeddingPort,
        index: RevisionIndexPort,
        *,
        reserve_pages: Callable[[IngestionJob, int], bool] | None = None,
    ) -> None:
        self._queue = queue
        self._extractor = extractor
        self._embedder = embedder
        self._index = index
        self._reserve_pages = reserve_pages

    def run_once(self) -> bool:
        """Claim and process at most one job; return whether a job was claimed."""
        job = self._queue.claim()
        if job is None:
            return False

        try:
            document = self._extractor.extract(job)
            pages = len(document.pages) + len(document.skipped_pages)
            if self._reserve_pages is not None and not self._reserve_pages(job, pages):
                self._queue.report_failure(job, "page_quota_exceeded", retryable=False)
                return True
            chunks = tuple(
                chunk_document(document, self._embedder.count_passage_tokens)
            )
            if not chunks:
                self._queue.report_failure(job, "no_chunks", retryable=False)
                return True

            vectors = self._embedder.embed_passages(
                tuple(chunk.search_text for chunk in chunks)
            )
            if len(vectors) != len(chunks) or any(not vector for vector in vectors):
                self._queue.report_failure(job, "invalid_vectors", retryable=False)
                return True

            indexed = tuple(
                IndexedChunk(chunk, tuple(float(value) for value in vector))
                for chunk, vector in zip(chunks, vectors, strict=True)
            )
            self._index.upsert_revision(job, indexed)
            self._queue.mark_ready(job)
        except PdfError as exc:
            self._queue.report_failure(
                job, _PDF_CODES.get(exc.kind, "invalid_pdf"), retryable=False
            )
        except AdapterFailure as exc:
            self._queue.report_failure(job, "adapter_failed", retryable=exc.retryable)
        except Exception:
            # Keep diagnostics and exception text at the adapter/logging boundary.
            self._queue.report_failure(job, "worker_failed", retryable=True)
        return True
