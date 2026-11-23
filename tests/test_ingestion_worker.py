from collections.abc import Sequence
from pathlib import Path
from uuid import UUID

import pytest

from ingestion.pdf import ExtractedDocument, PageText, PdfError
from ingestion.worker import (
    AdapterFailure,
    IndexedChunk,
    IngestionJob,
    IngestionWorker,
)

JOB = IngestionJob(
    UUID("00000000-0000-0000-0000-000000000001"),
    UUID("00000000-0000-0000-0000-000000000002"),
    UUID("00000000-0000-0000-0000-000000000003"),
    "stored/object-key",
    "source.pdf",
    1,
    1,
)


class Queue:
    def __init__(self) -> None:
        self.jobs: list[IngestionJob] = [JOB]
        self.ready: list[IngestionJob] = []
        self.failures: list[tuple[IngestionJob, str, bool]] = []

    def claim(self) -> IngestionJob | None:
        return self.jobs.pop(0) if self.jobs else None

    def mark_ready(self, job: IngestionJob) -> None:
        self.ready.append(job)

    def report_failure(
        self, job: IngestionJob, error_code: str, *, retryable: bool
    ) -> None:
        self.failures.append((job, error_code, retryable))


class Extractor:
    def __init__(
        self, document: ExtractedDocument | None = None, error: Exception | None = None
    ) -> None:
        self.document = document or ExtractedDocument(
            str(JOB.document_id), JOB.filename, (PageText(1, "alpha beta gamma"),), ()
        )
        self.error = error

    def extract(self, job: IngestionJob) -> ExtractedDocument:
        assert job == JOB
        if self.error:
            raise self.error
        return self.document


class Embedder:
    def __init__(self) -> None:
        self.fail = False

    def count_passage_tokens(self, text: str) -> int:
        return len(text.split())

    def embed_passages(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        if self.fail:
            raise AdapterFailure(retryable=True)
        return [(float(i), 1.0) for i, _ in enumerate(texts)]


class Index:
    def __init__(self) -> None:
        self.calls: list[tuple[IngestionJob, tuple[IndexedChunk, ...]]] = []
        self.fail = False

    def upsert_revision(
        self, job: IngestionJob, chunks: Sequence[IndexedChunk]
    ) -> None:
        if self.fail:
            raise AdapterFailure(retryable=True)
        self.calls.append((job, tuple(chunks)))


def worker(
    queue: Queue,
    extractor: Extractor | None = None,
    embedder: Embedder | None = None,
    index: Index | None = None,
) -> IngestionWorker:
    return IngestionWorker(
        queue, extractor or Extractor(), embedder or Embedder(), index or Index()
    )


def test_marks_ready_only_after_complete_revision_upsert() -> None:
    queue, index = Queue(), Index()
    service = worker(queue, index=index)

    assert service.run_once()

    assert queue.ready == [JOB]
    assert queue.failures == []
    assert index.calls[0][0] == JOB
    assert index.calls[0][1]


def test_index_failure_is_retryable_and_never_marks_ready() -> None:
    queue, index = Queue(), Index()
    index.fail = True

    worker(queue, index=index).run_once()

    assert queue.ready == []
    assert queue.failures == [(JOB, "adapter_failed", True)]


def test_page_quota_denial_prevents_index_publication() -> None:
    queue, index = Queue(), Index()
    reservations: list[tuple[UUID, int]] = []

    def reserve(job: IngestionJob, pages: int) -> bool:
        reservations.append((job.id, pages))
        return False

    service = IngestionWorker(
        queue, Extractor(), Embedder(), index, reserve_pages=reserve
    )
    assert service.run_once()
    assert reservations == [(JOB.id, 1)]
    assert queue.failures == [(JOB, "page_quota_exceeded", False)]
    assert not queue.ready and not index.calls


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (PdfError("invalid_pdf", Path("private.pdf"), "details"), "invalid_pdf"),
        (RuntimeError("secret path and exception text"), "worker_failed"),
    ],
)
def test_pdf_and_extraction_failures_do_not_mark_ready(
    error: Exception, expected: str
) -> None:
    queue = Queue()

    worker(queue, extractor=Extractor(error=error)).run_once()

    assert queue.ready == []
    assert queue.failures == [(JOB, expected, expected == "worker_failed")]
    assert "private.pdf" not in repr(queue.failures)
    assert "secret path" not in repr(queue.failures)


def test_empty_extraction_is_permanent_and_never_indexed() -> None:
    queue, index = Queue(), Index()
    empty = ExtractedDocument(str(JOB.document_id), JOB.filename, (), ())

    worker(queue, extractor=Extractor(document=empty), index=index).run_once()

    assert queue.ready == []
    assert queue.failures == [(JOB, "no_chunks", False)]
    assert index.calls == []


def test_deterministic_chunk_ids_survive_retry() -> None:
    ids_by_attempt: list[tuple[str, ...]] = []
    for _ in range(2):
        queue, index = Queue(), Index()
        worker(queue, index=index).run_once()
        ids_by_attempt.append(tuple(item.chunk.chunk_id for item in index.calls[0][1]))

    assert ids_by_attempt[0] == ids_by_attempt[1]
