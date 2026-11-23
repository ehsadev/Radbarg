"""Environment-configured polling process for persistent document ingestion."""

import os
import time
from pathlib import Path

from sqlalchemy import create_engine

from documents.adapters.files import LocalFileStore
from documents.adapters.ingestion import (
    PostgresIngestionQueue,
    PostgresVectorIndex,
    QdrantRestClient,
    StoredPdfExtractor,
)
from documents.adapters.postgres import DocumentCleanupWorker, PostgresDeletionQueue
from ingestion.embeddings import E5Encoder
from ingestion.worker import IngestionWorker
from ocr.service import TesseractAdapter


def main() -> None:
    database_url = os.environ["RADBARG_DATABASE_URL"]
    file_root = Path(os.environ.get("RADBARG_FILE_ROOT", "data/documents"))
    qdrant_url = os.environ.get("RADBARG_QDRANT_URL", "http://127.0.0.1:6333")
    collection = os.environ.get("RADBARG_QDRANT_COLLECTION", "radbarg_chunks")
    api_key = os.environ.get("RADBARG_QDRANT_API_KEY")
    poll_seconds = float(os.environ.get("RADBARG_WORKER_POLL_SECONDS", "2"))
    if poll_seconds <= 0:
        raise ValueError("RADBARG_WORKER_POLL_SECONDS must be positive")

    engine = create_engine(database_url, pool_pre_ping=True)
    files = LocalFileStore(file_root)
    qdrant = QdrantRestClient(qdrant_url, api_key=api_key)
    qdrant.ensure_collection(collection, vector_size=384)
    embedder = E5Encoder.load()
    recognizer = (
        TesseractAdapter(
            (os.environ.get("RADBARG_TESSERACT_COMMAND", "tesseract"),),
            timeout_seconds=float(os.environ.get("RADBARG_OCR_TIMEOUT_SECONDS", "20")),
            max_output_bytes=int(
                os.environ.get("RADBARG_OCR_MAX_OUTPUT_BYTES", "1000000")
            ),
        )
        if os.environ.get("RADBARG_OCR_ENABLED", "1").strip().lower()
        in {"1", "true", "yes", "on"}
        else None
    )
    worker = IngestionWorker(
        PostgresIngestionQueue(engine),
        StoredPdfExtractor(files, recognizer),
        embedder,
        PostgresVectorIndex(qdrant, collection, engine),
    )
    cleanup = DocumentCleanupWorker(
        PostgresDeletionQueue(engine),
        files,
        PostgresVectorIndex(qdrant, collection, engine),
    )
    try:
        while True:
            worked = worker.run_once()
            worked = cleanup.run_once() or worked
            if not worked:
                time.sleep(poll_seconds)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
