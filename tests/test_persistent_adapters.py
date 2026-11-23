from __future__ import annotations

import json
from collections.abc import Sequence
from typing import cast
from urllib.request import Request
from uuid import uuid4

import pytest
from sqlalchemy import Engine

from documents.adapters.ingestion import PostgresVectorIndex, QdrantSearchIndex
from ingestion.chunks import Chunk
from ingestion.worker import IndexedChunk, IngestionJob
from retrieval.service import StoredSearchHit, search_ready_documents


class RecordingQdrant:
    def __init__(self) -> None:
        self.collection: str | None = None
        self.points: list[dict[str, object]] = []

    def upsert(self, collection_name: str, points: list[dict[str, object]]) -> None:
        self.collection = collection_name
        self.points = points

    def delete_document(self, collection_name: str, document_id: object) -> None:
        del collection_name, document_id


def test_qdrant_points_have_stable_ids_and_citation_payload() -> None:
    owner_id = uuid4()
    document_id = uuid4()
    job = IngestionJob(uuid4(), document_id, owner_id, "opaque-key", "sample.pdf", 2, 1)
    chunk = Chunk(
        str(document_id), "sample.pdf", 3, 0, 15, "raw excerpt", "search text"
    )
    indexed = IndexedChunk(chunk, (0.25, 0.75))
    client = RecordingQdrant()
    adapter = PostgresVectorIndex(client, "chunks")

    adapter.upsert_revision(job, [indexed])
    first_id = client.points[0]["id"]
    adapter.upsert_revision(job, [indexed])

    assert client.collection == "chunks"
    assert client.points[0]["id"] == first_id
    assert client.points[0]["vector"] == [0.25, 0.75]
    assert client.points[0]["payload"] == {
        "owner_id": str(owner_id),
        "document_id": str(document_id),
        "index_revision": 2,
        "chunk_id": chunk.chunk_id,
        "document_name": "sample.pdf",
        "page_number": 3,
        "excerpt": "raw excerpt",
        "search_text": "search text",
        "provenance": "native",
    }


def test_search_ready_uses_server_documents_and_returns_citations() -> None:
    owner_id = str(uuid4())
    captured: dict[str, object] = {}

    class SearchIndex:
        def search_ready(
            self, owner: str, vector: Sequence[float], top_k: int
        ) -> Sequence[StoredSearchHit]:
            captured.update(owner=owner, vector=vector, top_k=top_k)
            return [StoredSearchHit("c1", "d1", "sample.pdf", 3, "excerpt", 0.9)]

    class Embedder:
        def count_passage_tokens(self, text: str) -> int:
            return len(text.split())

        def embed_query(self, text: str) -> Sequence[float]:
            assert text == "query"
            return (3.0, 4.0)

        def embed_passages(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
            del texts
            return ()

    results = search_ready_documents(
        owner_id, "query", Embedder(), SearchIndex(), top_k=2
    )

    assert captured == {"owner": owner_id, "vector": [0.6, 0.8], "top_k": 2}
    assert results == [StoredSearchHit("c1", "d1", "sample.pdf", 3, "excerpt", 0.9)]


def test_qdrant_search_returns_empty_without_ready_documents(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        QdrantSearchIndex, "_ready_document_revisions", lambda self, owner: []
    )
    index = QdrantSearchIndex(engine=None, url="http://localhost", collection_name="x")  # type: ignore[arg-type]
    assert index.search_ready(str(uuid4()), [1.0, 0.0], 4) == []


def test_qdrant_search_sends_owner_filters_and_rechecks_ready_ids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from documents.adapters import ingestion

    owner_id = str(uuid4())
    ready_id = str(uuid4())
    other_id = str(uuid4())
    captured: dict[str, object] = {}

    class Response:
        status = 200

        def __enter__(self) -> Response:
            return self

        def __exit__(self, *args: object) -> None:
            del args

        def read(self) -> bytes:
            return json.dumps(
                {
                    "result": {
                        "points": [
                            {
                                "payload": {
                                    "owner_id": owner_id,
                                    "document_id": ready_id,
                                    "index_revision": 2,
                                    "chunk_id": "ok",
                                    "document_name": "ok.pdf",
                                    "page_number": 1,
                                    "excerpt": "safe",
                                },
                                "score": 0.8,
                            },
                            {
                                "payload": {
                                    "owner_id": owner_id,
                                    "document_id": other_id,
                                    "index_revision": 2,
                                    "chunk_id": "deleted",
                                    "document_name": "gone.pdf",
                                    "page_number": 1,
                                    "excerpt": "stale",
                                },
                                "score": 0.99,
                            },
                            {
                                "payload": {
                                    "owner_id": owner_id,
                                    "document_id": ready_id,
                                    "index_revision": 1,
                                    "chunk_id": "stale-revision",
                                    "document_name": "old.pdf",
                                    "page_number": 1,
                                    "excerpt": "old index",
                                },
                                "score": 0.95,
                            },
                            {
                                "payload": {
                                    "owner_id": str(uuid4()),
                                    "document_id": ready_id,
                                    "index_revision": 2,
                                    "chunk_id": "wrong-owner",
                                    "document_name": "private.pdf",
                                    "page_number": 1,
                                    "excerpt": "secret",
                                },
                                "score": 1.0,
                            },
                        ]
                    }
                }
            ).encode()

    def open_request(request: object, timeout: float) -> Response:
        captured["request"] = request
        captured["timeout"] = timeout
        return Response()

    monkeypatch.setattr(ingestion, "urlopen", open_request)
    index = QdrantSearchIndex(
        engine=cast(Engine, None),
        url="http://localhost",
        collection_name="chunks",
    )
    monkeypatch.setattr(
        index, "_ready_document_revisions", lambda user: [(ready_id, 2)]
    )

    hits = index.search_ready(owner_id, [1.0, 0.0], 5)
    request = cast(Request, captured["request"])
    assert request.data is not None
    body = json.loads(cast(bytes, request.data))
    assert body["filter"]["must"] == [
        {"key": "owner_id", "match": {"value": owner_id}},
    ]
    assert body["filter"]["should"] == [
        {
            "must": [
                {"key": "document_id", "match": {"value": ready_id}},
                {"key": "index_revision", "match": {"value": 2}},
            ]
        }
    ]
    assert [hit.chunk_id for hit in hits] == ["ok"]
