"""HTTP contracts and routes for conversation use cases."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from answers.application import AnswerError
from conversations.account_answering import (
    AccountAnswerQuotaExceeded,
    AccountModelAccessDenied,
)
from conversations.service import ConversationService, MessageRecord
from documents.http import RequestOwner


class ConversationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(default="New conversation", max_length=200)


class ConversationView(BaseModel):
    id: UUID
    title: str
    created_at: datetime
    updated_at: datetime


class MessageCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str = Field(min_length=1, max_length=8000)


class CitationView(BaseModel):
    chunk_id: str
    document_id: str
    document_name: str
    page_number: int
    excerpt: str
    provenance: str
    available: bool


class MessageView(BaseModel):
    id: UUID
    role: str
    content: str
    status: str
    created_at: datetime
    citations: list[CitationView]


class MessageList(BaseModel):
    messages: list[MessageView]


def get_conversation_service(request: Request) -> ConversationService:
    service: ConversationService | None = getattr(
        request.app.state, "conversation_service", None
    )
    if service is None:
        raise HTTPException(
            status_code=503, detail="Conversation service is not configured"
        )
    return service


ConversationServiceDependency = Annotated[
    ConversationService, Depends(get_conversation_service)
]
router = APIRouter(prefix="/conversations", tags=["conversations"])


@router.post("", response_model=ConversationView, status_code=status.HTTP_201_CREATED)
async def create_conversation(
    body: ConversationCreate,
    owner_id: RequestOwner,
    service: ConversationServiceDependency,
) -> ConversationView:
    try:
        record = await run_in_threadpool(service.create, owner_id, body.title)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return ConversationView(**record.__dict__)


@router.get("", response_model=list[ConversationView])
async def list_conversations(
    owner_id: RequestOwner,
    service: ConversationServiceDependency,
    limit: int = Query(default=20, ge=1, le=100),
) -> list[ConversationView]:
    records = await run_in_threadpool(service.list_owned, owner_id, limit)
    return [ConversationView(**record.__dict__) for record in records]


@router.get("/{conversation_id}/messages", response_model=MessageList)
async def get_messages(
    conversation_id: UUID,
    owner_id: RequestOwner,
    service: ConversationServiceDependency,
    limit: int = Query(default=100, ge=1, le=200),
) -> MessageList:
    try:
        records = await run_in_threadpool(
            service.history, owner_id, conversation_id, limit
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if records is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return MessageList(messages=[_message_view(row) for row in records])


@router.post("/{conversation_id}/messages", response_model=MessageList)
async def ask_question(
    conversation_id: UUID,
    body: MessageCreate,
    owner_id: RequestOwner,
    service: ConversationServiceDependency,
) -> MessageList:
    try:
        records = await run_in_threadpool(
            service.ask, owner_id, conversation_id, body.content
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except AccountModelAccessDenied as exc:
        raise HTTPException(
            status_code=403, detail="Account model access is unavailable"
        ) from exc
    except AccountAnswerQuotaExceeded as exc:
        raise HTTPException(
            status_code=429, detail="Account answer quota reached"
        ) from exc
    except AnswerError as exc:
        raise HTTPException(status_code=502, detail="Answer provider failed") from exc
    if records is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return MessageList(messages=[_message_view(row) for row in records])


def _message_view(row: MessageRecord) -> MessageView:
    return MessageView(
        id=row.id,
        role=row.role,
        content=row.content,
        status=row.status,
        created_at=row.created_at,
        citations=[
            CitationView(
                chunk_id=citation.chunk_id,
                document_id=citation.document_id,
                document_name=citation.document_name,
                page_number=citation.page_number,
                excerpt=citation.excerpt,
                provenance=citation.provenance,
                available=row.citations_available[index]
                if index < len(row.citations_available)
                else False,
            )
            for index, citation in enumerate(row.citations)
        ],
    )
