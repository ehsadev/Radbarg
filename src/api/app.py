"""Composition root for the local persistent API."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import Engine

from conversations.adapters import PostgresConversationRepository
from conversations.http import router as conversations_router
from conversations.service import ConversationAnswerer, ConversationService
from documents.adapters.files import LocalFileStore
from documents.adapters.ingestion import PostgresVectorIndex, QdrantRestClient
from documents.adapters.owners import PostgresOwnerRegistry
from documents.adapters.postgres import PostgresDocumentCatalog
from documents.contracts import OwnerRegistry, resolve_local_owner
from documents.http import router as documents_router
from documents.service import DocumentDeletionService, DocumentService


def create_app(
    configured_owner_id: str,
    engine: Engine,
    file_root: str = "data/documents",
    qdrant_url: str = "http://127.0.0.1:6333",
    qdrant_collection: str = "radbarg_chunks",
    qdrant_api_key: str | None = None,
    conversation_answerer: ConversationAnswerer | None = None,
) -> FastAPI:
    from pathlib import Path

    catalog = PostgresDocumentCatalog(engine)
    files = LocalFileStore(Path(file_root))
    service = DocumentService(catalog, files)
    conversation_service = (
        ConversationService(
            PostgresConversationRepository(engine), conversation_answerer
        )
        if conversation_answerer is not None
        else None
    )
    app = create_local_app(
        configured_owner_id,
        PostgresOwnerRegistry(engine),
        service,
        conversation_service,
    )
    app.state.document_deletion_service = DocumentDeletionService(
        catalog,
        files,
        PostgresVectorIndex(
            QdrantRestClient(qdrant_url, api_key=qdrant_api_key),
            qdrant_collection,
            engine,
        ),
    )
    return app


def create_local_app(
    configured_owner_id: str,
    registry: OwnerRegistry,
    document_service: DocumentService | None = None,
    conversation_service: ConversationService | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.local_owner_id = resolve_local_owner(configured_owner_id, registry)
        yield

    app = FastAPI(title="Radbarg", lifespan=lifespan)
    if document_service is not None:
        app.state.document_service = document_service
    if conversation_service is not None:
        app.state.conversation_service = conversation_service
    app.include_router(documents_router)
    app.include_router(conversations_router)
    return app
