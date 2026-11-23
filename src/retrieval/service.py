"""Rank page-local excerpts in memory using exact cosine similarity."""

from collections.abc import Sequence
from dataclasses import dataclass
from math import hypot, isfinite, sumprod
from typing import Protocol

from ingestion.chunks import (
    OVERLAP_WORDS,
    PASSAGE_TOKEN_BUDGET,
    Chunk,
    chunk_document,
    normalize_for_search,
)
from ingestion.pdf import ExtractedDocument


class Embedder(Protocol):
    def count_passage_tokens(self, text: str) -> int: ...

    def embed_query(self, text: str) -> Sequence[float]: ...

    def embed_passages(self, texts: Sequence[str]) -> Sequence[Sequence[float]]: ...


@dataclass(frozen=True)
class SearchHit:
    chunk: Chunk
    score: float


@dataclass(frozen=True)
class StoredSearchHit:
    """Persistent hit payload with similarity from the vector index."""

    chunk_id: str
    document_id: str
    document_name: str
    page_number: int
    excerpt: str
    score: float
    provenance: str = "native"


class PersistentSearchPort(Protocol):
    def search_ready(
        self, owner_id: str, query_vector: Sequence[float], top_k: int
    ) -> Sequence[StoredSearchHit]: ...


def search_ready_documents(
    owner_id: str,
    query: str,
    embedder: Embedder,
    index: PersistentSearchPort,
    *,
    top_k: int = 5,
) -> list[StoredSearchHit]:
    """Search the persistent index and retain citations from stored payloads."""
    normalized = normalize_for_search(query)
    if not normalized:
        raise ValueError("query must contain text")
    if top_k < 1:
        raise ValueError("top_k must be positive")
    vector = _unit_vector(embedder.embed_query(normalized))
    return list(index.search_ready(owner_id, vector, top_k))


def search_documents(
    documents: Sequence[ExtractedDocument],
    query: str,
    embedder: Embedder,
    *,
    top_k: int = 5,
    chunk_token_budget: int = PASSAGE_TOKEN_BUDGET,
    chunk_overlap_words: int = OVERLAP_WORDS,
) -> list[SearchHit]:
    query = normalize_for_search(query)
    if not query:
        raise ValueError("query must contain text")
    if top_k < 1:
        raise ValueError("top_k must be positive")

    unique_documents: dict[str, ExtractedDocument] = {}
    for document in documents:
        unique_documents.setdefault(document.document_id, document)
    chunks = [
        chunk
        for document in unique_documents.values()
        for chunk in chunk_document(
            document,
            embedder.count_passage_tokens,
            max_tokens=chunk_token_budget,
            overlap_words=chunk_overlap_words,
        )
    ]
    if not chunks:
        raise ValueError("no searchable text in the supplied PDFs")

    query_vector = _unit_vector(embedder.embed_query(query))
    vectors = embedder.embed_passages([chunk.search_text for chunk in chunks])
    hits = [
        SearchHit(chunk, sumprod(query_vector, _unit_vector(vector)))
        for chunk, vector in zip(chunks, vectors, strict=True)
    ]
    return sorted(hits, key=lambda hit: -hit.score)[:top_k]


def _unit_vector(vector: Sequence[float]) -> list[float]:
    length = hypot(*vector)
    if length == 0 or not isfinite(length):
        raise ValueError("embedding must have a finite nonzero norm")
    return [value / length for value in vector]
