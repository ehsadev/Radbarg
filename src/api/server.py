"""Environment-configured ASGI factory for the persistent document API."""

import os
from collections.abc import Sequence

from fastapi import FastAPI
from sqlalchemy import create_engine

from api.app import create_app as build_app
from conversations.answering import PersistentRagAnswerer
from documents.adapters.ingestion import QdrantSearchIndex
from ingestion.embeddings import E5Encoder
from providers.openai_compatible import OpenAICompatibleProvider


class LazyE5Encoder:
    def __init__(self) -> None:
        self._encoder: E5Encoder | None = None

    def _get(self) -> E5Encoder:
        if self._encoder is None:
            self._encoder = E5Encoder.load()
        return self._encoder

    def count_passage_tokens(self, text: str) -> int:
        return self._get().count_passage_tokens(text)

    def embed_passages(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        return self._get().embed_passages(texts)

    def embed_query(self, text: str) -> Sequence[float]:
        return self._get().embed_query(text)


def create_app() -> FastAPI:
    engine = create_engine(os.environ["RADBARG_DATABASE_URL"], pool_pre_ping=True)
    qdrant_url = os.environ.get("RADBARG_QDRANT_URL", "http://127.0.0.1:6333")
    qdrant_collection = os.environ.get("RADBARG_QDRANT_COLLECTION", "radbarg_chunks")
    qdrant_api_key = os.environ.get("RADBARG_QDRANT_API_KEY")
    answerer = PersistentRagAnswerer(
        LazyE5Encoder(),
        QdrantSearchIndex(
            engine, qdrant_url, qdrant_collection, api_key=qdrant_api_key
        ),
        OpenAICompatibleProvider.from_environment(),
        max_tokens=int(os.environ.get("RADBARG_LLM_CONTEXT_BUDGET", "4096")),
        reserved_output_tokens=int(
            os.environ.get("RADBARG_LLM_MAX_OUTPUT_TOKENS", "512")
        ),
    )
    app = build_app(
        os.environ["RADBARG_LOCAL_OWNER_ID"],
        engine,
        os.environ.get("RADBARG_FILE_ROOT", "data/documents"),
        qdrant_url,
        qdrant_collection,
        qdrant_api_key,
        answerer,
    )
    app.router.on_shutdown.append(engine.dispose)
    return app
