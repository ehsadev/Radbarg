from collections.abc import Sequence
from dataclasses import replace
from io import BytesIO
from json import dumps
from pathlib import Path
from typing import cast
from unittest.mock import create_autospec
from uuid import UUID, uuid4

import pymupdf

from answers.application import AnswerProvider
from conversations.answering import PersistentRagAnswerer
from documents.adapters.files import LocalFileStore
from documents.adapters.ingestion import PostgresVectorIndex, StoredPdfExtractor
from ingestion.worker import IngestionJob, IngestionWorker
from retrieval.service import Embedder, PersistentSearchPort, StoredSearchHit


class FakeRecognizer:
    def recognize(self, png: bytes, languages: tuple[str, ...]) -> str:
        assert png.startswith(b"\x89PNG\r\n\x1a\n")
        assert languages == ("fas", "eng")
        return "Persian scanned page"


class RetryQueue:
    def __init__(self, job: IngestionJob) -> None:
        self.jobs = [job]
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
        if retryable:
            self.jobs.append(replace(job, attempt_count=job.attempt_count + 1))


class FakeEmbedder:
    def count_passage_tokens(self, text: str) -> int:
        return len(text.split())

    def embed_passages(self, texts: Sequence[str]) -> tuple[tuple[float, ...], ...]:
        return tuple((1.0, 0.0) for _ in texts)


class TransientQdrant:
    def __init__(self) -> None:
        self.attempts = 0
        self.points: list[dict[str, object]] = []

    def upsert(self, collection_name: str, points: list[dict[str, object]]) -> None:
        self.attempts += 1
        assert collection_name == "test_collection"
        if self.attempts == 1:
            raise OSError("temporary vector service failure")
        self.points.extend(points)

    def delete_document(self, collection_name: str, document_id: UUID) -> None:
        raise NotImplementedError


def test_ingestion_ocr_merges_scanned_pages_with_native_text(tmp_path: Path) -> None:
    pdf_bytes = make_pdf(scanned_pages=(2,))
    files = LocalFileStore(tmp_path)
    storage_key, _ = files.put_stream(BytesIO(pdf_bytes), len(pdf_bytes) + 1)
    job = IngestionJob(uuid4(), uuid4(), uuid4(), storage_key, "mixed.pdf", 1, 1)

    extracted = StoredPdfExtractor(files, FakeRecognizer()).extract(job)

    assert [page.page_number for page in extracted.pages] == [1, 2]
    assert extracted.pages[0].provenance == "native"
    assert extracted.pages[0].raw_text.strip() == "Native page"
    assert extracted.pages[1].provenance == "ocr"
    assert extracted.pages[1].raw_text == "Persian scanned page"
    assert extracted.skipped_pages == ()


def test_ingestion_ocr_handles_pdf_with_only_scanned_pages(tmp_path: Path) -> None:
    pdf_bytes = make_pdf(scanned_pages=(1, 2))
    files = LocalFileStore(tmp_path)
    storage_key, _ = files.put_stream(BytesIO(pdf_bytes), len(pdf_bytes) + 1)
    job = IngestionJob(uuid4(), uuid4(), uuid4(), storage_key, "scanned.pdf", 1, 1)

    extracted = StoredPdfExtractor(files, FakeRecognizer()).extract(job)

    assert [page.page_number for page in extracted.pages] == [1, 2]
    assert all(page.provenance == "ocr" for page in extracted.pages)


def test_worker_retries_mixed_ocr_and_indexes_original_page_provenance(
    tmp_path: Path,
) -> None:
    pdf_bytes = make_pdf(scanned_pages=(2,))
    files = LocalFileStore(tmp_path)
    storage_key, _ = files.put_stream(BytesIO(pdf_bytes), len(pdf_bytes) + 1)
    job = IngestionJob(uuid4(), uuid4(), uuid4(), storage_key, "mixed.pdf", 1, 1)
    queue = RetryQueue(job)
    qdrant = TransientQdrant()
    index = PostgresVectorIndex(qdrant, "test_collection")
    worker = IngestionWorker(
        queue,
        StoredPdfExtractor(files, FakeRecognizer()),
        FakeEmbedder(),
        index,
    )

    assert worker.run_once()
    assert queue.ready == []
    assert queue.failures == [(job, "adapter_failed", True)]
    assert qdrant.points == []

    assert worker.run_once()

    assert len(queue.ready) == 1
    assert queue.ready[0].document_id == job.document_id
    assert qdrant.attempts == 2
    payloads = [cast(dict[str, object], point["payload"]) for point in qdrant.points]
    assert {payload["document_id"] for payload in payloads} == {str(job.document_id)}
    assert {
        (payload["page_number"], payload["provenance"]) for payload in payloads
    } == {
        (1, "native"),
        (2, "ocr"),
    }
    assert all(payload["owner_id"] == str(job.owner_id) for payload in payloads)
    scanned = next(payload for payload in payloads if payload["page_number"] == 2)
    hit = StoredSearchHit(
        str(scanned["chunk_id"]),
        str(scanned["document_id"]),
        str(scanned["document_name"]),
        2,
        str(scanned["excerpt"]),
        1.0,
        "ocr",
    )
    search = create_autospec(PersistentSearchPort, instance=True)
    search.search_ready.return_value = [hit]
    embedder = create_autospec(Embedder, instance=True)
    embedder.count_passage_tokens.return_value = 5
    embedder.embed_query.return_value = (1.0,)
    provider = create_autospec(AnswerProvider, instance=True)
    provider.count_prompt_tokens.return_value = 100
    provider.generate.return_value = dumps(
        {
            "answer": hit.excerpt,
            "insufficient_evidence": False,
            "citation_ids": [hit.chunk_id],
        }
    )
    answer = PersistentRagAnswerer(embedder, search, provider).answer(
        job.owner_id, (), "Which page contains the scan?"
    )
    [citation] = answer.citations
    search.search_ready.assert_called_once_with(str(job.owner_id), [1.0], 5)
    assert citation.document_id == str(job.document_id)
    assert (citation.page_number, citation.provenance, citation.excerpt) == (
        2,
        "ocr",
        hit.excerpt,
    )


def make_pdf(*, scanned_pages: tuple[int, ...]) -> bytes:
    document = pymupdf.open()  # type: ignore[no-untyped-call]
    first = document.new_page()
    if 1 in scanned_pages:
        insert_scanned_image(first)
    else:
        first.insert_text((72, 72), "Native page")
    second = document.new_page()
    if 2 in scanned_pages:
        insert_scanned_image(second)
    else:
        second.insert_text((72, 72), "Native page two")
    content = bytes(document.tobytes())  # type: ignore[no-untyped-call]
    document.close()  # type: ignore[no-untyped-call]
    return content


def insert_scanned_image(page: pymupdf.Page) -> None:
    rect = pymupdf.IRect(0, 0, 16, 16)  # type: ignore[no-untyped-call]
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, rect, False)  # type: ignore[no-untyped-call]
    pixmap.clear_with(255)  # type: ignore[no-untyped-call]
    page.insert_image(page.rect, stream=pixmap.tobytes("png"))  # type: ignore[no-untyped-call]
