"""HTTP contracts and routes for the persistent document catalog."""

import base64
import binascii
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import PurePath
from typing import Annotated, Protocol
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from documents.contracts import DocumentStatus
from documents.service import DocumentDeletionService, DocumentService, UploadTooLarge
from identity.http import SESSION_COOKIE


class DocumentAccepted(BaseModel):
    document_id: UUID
    status: DocumentStatus


class DocumentSummary(BaseModel):
    document_id: UUID
    filename: str
    status: DocumentStatus


class DocumentPage(BaseModel):
    documents: list[DocumentSummary]
    next_cursor: str | None = None


class DocumentPageQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit: int = Field(default=20, ge=1, le=100)
    cursor: str | None = Field(default=None, min_length=1, max_length=512)


def local_owner(request: Request) -> UUID:
    owner_id: UUID = request.app.state.local_owner_id
    return owner_id


class SessionResolver(Protocol):
    def resolve_session(self, token: str, now: datetime) -> UUID | None: ...


def request_owner(
    request: Request,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
    ],
) -> UUID:
    sessions: SessionResolver | None = request.app.state.sessions
    if sessions is None:
        return local_owner(request)
    if credentials is not None:
        owner_id = sessions.resolve_session(credentials.credentials, datetime.now(UTC))
        if owner_id is not None:
            return owner_id
    elif request.app.state.browser_origin is not None:
        token = request.cookies.get(SESSION_COOKIE)
        if token is not None:
            if (
                request.method not in {"GET", "HEAD", "OPTIONS"}
                and request.headers.get("origin") != request.app.state.browser_origin
            ):
                raise HTTPException(status_code=403, detail="Origin not allowed")
            owner_id = sessions.resolve_session(token, datetime.now(UTC))
            if owner_id is not None:
                return owner_id
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Valid session required",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_document_service(request: Request) -> DocumentService:
    service: DocumentService = request.app.state.document_service
    return service


RequestOwner = Annotated[UUID, Depends(request_owner)]
DocumentServiceDependency = Annotated[DocumentService, Depends(get_document_service)]


def get_deletion_service(request: Request) -> DocumentDeletionService:
    service: DocumentDeletionService = request.app.state.document_deletion_service
    return service


DocumentDeletionServiceDependency = Annotated[
    DocumentDeletionService, Depends(get_deletion_service)
]

router = APIRouter(prefix="/documents", tags=["documents"])
MAX_UPLOAD_BYTES = 25 * 1024 * 1024


def _encode_cursor(created_at: datetime, document_id: UUID) -> str:
    value = f"{created_at.isoformat()}|{document_id}"
    return base64.urlsafe_b64encode(value.encode()).decode().rstrip("=")


def _decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        decoded = base64.urlsafe_b64decode(padded).decode()
        timestamp, identifier = decoded.split("|", maxsplit=1)
        return datetime.fromisoformat(timestamp), UUID(identifier)
    except (ValueError, UnicodeDecodeError, binascii.Error) as error:
        raise HTTPException(
            status_code=400, detail="Invalid pagination cursor"
        ) from error


async def _validate_pdf(upload: UploadFile) -> str:
    filename = PurePath((upload.filename or "document.pdf").replace("\\", "/")).name
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=415, detail="Only PDF files are supported")
    signature = await upload.read(5)
    await upload.seek(0)
    if not signature.startswith(b"%PDF-"):
        raise HTTPException(status_code=415, detail="Uploaded file is not a PDF")
    return filename or "document.pdf"


@router.post("", response_model=DocumentAccepted, status_code=status.HTTP_202_ACCEPTED)
async def upload_document(
    upload: UploadFile,
    request: Request,
    owner_id: RequestOwner,
    service: DocumentServiceDependency,
) -> DocumentAccepted:
    filename = await _validate_pdf(upload)
    resolve_limit: Callable[[UUID], int] | None = getattr(
        request.app.state, "resolve_upload_limit", None
    )
    max_bytes = MAX_UPLOAD_BYTES
    if resolve_limit is not None:
        max_bytes = min(max_bytes, await run_in_threadpool(resolve_limit, owner_id))
        if max_bytes <= 0:
            raise HTTPException(
                status_code=403, detail="Account upload access is unavailable"
            )
    try:
        result = await run_in_threadpool(
            service.register, owner_id, filename, upload.file, max_bytes
        )
    except UploadTooLarge as error:
        detail = (
            "PDF exceeds the 25 MiB limit"
            if max_bytes == MAX_UPLOAD_BYTES
            else f"PDF exceeds the {max_bytes}-byte upload limit"
        )
        raise HTTPException(status_code=413, detail=detail) from error
    return DocumentAccepted(
        document_id=result.document_id,
        status=DocumentStatus(result.status),
    )


@router.get("", response_model=DocumentPage)
def list_documents(
    owner_id: RequestOwner,
    service: DocumentServiceDependency,
    limit: int = Query(default=20, ge=1, le=100),
    cursor: str | None = Query(default=None, min_length=1, max_length=512),
) -> DocumentPage:
    decoded_cursor = _decode_cursor(cursor) if cursor else None
    result = service.list_owned(owner_id, limit, decoded_cursor)
    next_cursor = (
        _encode_cursor(result.documents[-1].created_at, result.documents[-1].id)
        if result.has_more and result.documents
        else None
    )
    return DocumentPage(
        documents=[
            DocumentSummary(
                document_id=row.id,
                filename=row.original_filename,
                status=DocumentStatus(row.status),
            )
            for row in result.documents
        ],
        next_cursor=next_cursor,
    )


@router.get("/{document_id}", response_model=DocumentSummary)
def get_document(
    document_id: UUID,
    owner_id: RequestOwner,
    service: DocumentServiceDependency,
) -> DocumentSummary:
    row = service.get_owned(owner_id, document_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return DocumentSummary(
        document_id=row.id,
        filename=row.original_filename,
        status=DocumentStatus(row.status),
    )


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    document_id: UUID,
    owner_id: RequestOwner,
    service: DocumentDeletionServiceDependency,
) -> None:
    deleted = await run_in_threadpool(service.delete, owner_id, document_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Document not found")
