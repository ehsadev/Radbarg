"""Transactional storage for demo metadata and model-keyed vector indexes."""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from ingestion.chunks import Chunk


@dataclass(frozen=True)
class Document:
    id: str
    name: str
    pages: int


@dataclass(frozen=True)
class IndexedChunk:
    chunk: Chunk
    vector: list[float]


class DemoStore:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.files = self.root / "pdfs"
        self.files.mkdir(parents=True, exist_ok=True)
        self.database = self.root / "library.sqlite3"
        with self._connection() as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS document (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    pages INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS document_index (
                    document_id TEXT NOT NULL REFERENCES document(id),
                    model TEXT NOT NULL,
                    passages TEXT NOT NULL,
                    PRIMARY KEY (document_id, model)
                );
                """)

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.database)
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            with connection:
                yield connection
        finally:
            connection.close()

    def document(self, document_id: str) -> Document | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT id, name, pages FROM document WHERE id = ?", (document_id,)
            ).fetchone()
        return Document(*row) if row else None

    def documents(self) -> list[Document]:
        with self._connection() as connection:
            return [
                Document(*row)
                for row in connection.execute(
                    "SELECT id, name, pages FROM document ORDER BY rowid DESC"
                )
            ]

    def pdf_path(self, document: Document) -> Path:
        return self.files / f"{document.id}.pdf"

    def save(self, document: Document, model: str, index: list[IndexedChunk]) -> None:
        passages = [
            [
                row.chunk.page_number,
                row.chunk.start,
                row.chunk.end,
                row.chunk.excerpt,
                row.vector,
            ]
            for row in index
        ]
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO document(id, name, pages) VALUES(?, ?, ?) ON CONFLICT DO NOTHING",
                (document.id, document.name, document.pages),
            )
            connection.execute(
                "INSERT INTO document_index(document_id, model, passages) "
                "VALUES(?, ?, ?) ON CONFLICT DO NOTHING",
                (
                    document.id,
                    model,
                    json.dumps(passages, ensure_ascii=False, allow_nan=False),
                ),
            )

    def index(self, document: Document, model: str) -> list[IndexedChunk] | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT passages FROM document_index WHERE document_id = ? AND model = ?",
                (document.id, model),
            ).fetchone()
        if row is None:
            return None
        return [
            IndexedChunk(
                Chunk(document.id, document.name, page, start, end, excerpt, ""),
                vector,
            )
            for page, start, end, excerpt, vector in json.loads(row[0])
        ]
