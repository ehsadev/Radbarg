from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import cast
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from starlette.requests import Request

from api.app import create_local_app
from documents.adapters.files import LocalFileStore
from documents.contracts import DocumentStatus
from documents.http import (
    DocumentAccepted,
    DocumentPage,
    DocumentPageQuery,
    DocumentSummary,
    local_owner,
)
from documents.service import (
    DocumentPageResult,
    DocumentRecord,
    DocumentService,
)


class RecordingOwnerRegistry:
    def __init__(self) -> None:
        self.owners: list[UUID] = []

    def ensure_local_owner(self, owner_id: UUID) -> None:
        self.owners.append(owner_id)


def test_owner_dependency_uses_startup_configuration() -> None:
    owner_id = uuid4()
    registry = RecordingOwnerRegistry()
    app = create_local_app(str(owner_id), registry)
    request = Request(
        {
            "type": "http",
            "app": app,
            "query_string": f"owner_id={uuid4()}".encode(),
        }
    )

    with TestClient(app):
        assert local_owner(request) == owner_id
    assert registry.owners == [owner_id]


def test_invalid_owner_fails_before_registry_access() -> None:
    registry = RecordingOwnerRegistry()
    app = create_local_app("invalid", registry)

    with pytest.raises(ValueError):
        with TestClient(app):
            pytest.fail("Startup accepted an invalid UUID")
    assert registry.owners == []


def test_document_responses_preserve_id_and_status() -> None:
    document_id = uuid4()
    accepted = DocumentAccepted(document_id=document_id, status=DocumentStatus.QUEUED)
    assert accepted.model_dump(mode="json") == {
        "document_id": str(document_id),
        "status": "queued",
    }
    duplicate = DocumentAccepted(document_id=document_id, status=DocumentStatus.READY)
    assert duplicate.model_dump(mode="json")["status"] == "ready"
    summary = DocumentSummary(
        document_id=document_id, filename="sample.pdf", status=DocumentStatus.READY
    )
    page = DocumentPage(documents=[summary])
    assert page.model_dump(mode="json") == {
        "documents": [
            {
                "document_id": str(document_id),
                "filename": "sample.pdf",
                "status": "ready",
            }
        ],
        "next_cursor": None,
    }


@pytest.mark.parametrize("limit", [0, 101])
def test_document_page_size_is_bounded(limit: int) -> None:
    with pytest.raises(ValidationError):
        DocumentPageQuery.model_validate({"limit": limit})


class InMemoryCatalog:
    def __init__(self) -> None:
        self.documents: dict[UUID, dict[str, object]] = {}
        self.jobs: list[UUID] = []

    def find_by_digest(self, owner_id: UUID, sha256: str) -> tuple[UUID, str] | None:
        for document_id, row in self.documents.items():
            if row["owner_id"] == owner_id and row["sha256"] == sha256:
                return document_id, str(row["status"])
        return None

    def create_queued(
        self, owner_id: UUID, storage_key: str, filename: str, sha256: str
    ) -> tuple[UUID, str, bool]:
        document_id = uuid4()
        self.documents[document_id] = {
            "owner_id": owner_id,
            "storage_key": storage_key,
            "filename": filename,
            "sha256": sha256,
            "status": "queued",
            "created_at": datetime.now(UTC),
        }
        self.jobs.append(document_id)
        return document_id, "queued", True

    def list_owned(
        self, owner_id: UUID, limit: int, cursor: tuple[datetime, UUID] | None
    ) -> DocumentPageResult:
        rows = [
            DocumentRecord(
                id=document_id,
                original_filename=str(row["filename"]),
                status=str(row["status"]),
                created_at=cast(datetime, row["created_at"]),
            )
            for document_id, row in self.documents.items()
            if row["owner_id"] == owner_id
            and (cursor is None or (row["created_at"], document_id) < cursor)
        ]
        rows.sort(key=lambda row: (row.created_at, row.id), reverse=True)
        return DocumentPageResult(tuple(rows[:limit]), len(rows) > limit)

    def get_owned(self, owner_id: UUID, document_id: UUID) -> DocumentRecord | None:
        row = self.documents.get(document_id)
        if row is None or row["owner_id"] != owner_id:
            return None
        return DocumentRecord(
            id=document_id,
            original_filename=str(row["filename"]),
            status=str(row["status"]),
            created_at=cast(datetime, row["created_at"]),
        )


def test_upload_is_owner_scoped_and_duplicate_does_not_enqueue_twice() -> None:
    with TemporaryDirectory() as temporary_directory:
        owner_id = uuid4()
        other_owner_id = uuid4()
        registry = RecordingOwnerRegistry()
        catalog = InMemoryCatalog()
        files = LocalFileStore(Path(temporary_directory))
        service = DocumentService(catalog, files)
        app = create_local_app(str(owner_id), registry, service)

        with TestClient(app) as client:
            response = client.post(
                "/documents",
                files={
                    "upload": (
                        "../../sample.pdf",
                        BytesIO(b"%PDF-1.7 sample"),
                        "application/pdf",
                    )
                },
            )
            assert response.status_code == 202
            first_document = response.json()
            duplicate_response = client.post(
                "/documents",
                files={
                    "upload": (
                        "renamed.pdf",
                        BytesIO(b"%PDF-1.7 sample"),
                        "application/pdf",
                    )
                },
            )
            assert duplicate_response.status_code == 202
            assert duplicate_response.json() == first_document
            assert len(catalog.jobs) == 1

            listed = client.get("/documents")
            assert listed.status_code == 200
            assert [item["document_id"] for item in listed.json()["documents"]] == [
                first_document["document_id"]
            ]

            owner_document = client.get(f"/documents/{first_document['document_id']}")
            assert owner_document.status_code == 200
            assert owner_document.json()["filename"] == "sample.pdf"

        other_app = create_local_app(
            str(other_owner_id), RecordingOwnerRegistry(), service
        )
        with TestClient(other_app) as client:
            denied_document = client.get(f"/documents/{first_document['document_id']}")
            assert denied_document.status_code == 404

        assert len(list(Path(temporary_directory).iterdir())) == 1


@pytest.mark.parametrize(
    ("filename", "content", "expected_status"),
    [
        ("sample.txt", b"%PDF-1.7 sample", 415),
        ("sample.pdf", b"not a PDF", 415),
    ],
)
def test_upload_rejects_invalid_files(
    filename: str, content: bytes, expected_status: int
) -> None:
    owner_id = uuid4()
    registry = RecordingOwnerRegistry()
    catalog = InMemoryCatalog()
    app = create_local_app(
        str(owner_id),
        registry,
        DocumentService(catalog, LocalFileStore(Path("unused"))),
    )
    with TestClient(app) as client:
        response = client.post(
            "/documents",
            files={"upload": (filename, BytesIO(content), "application/pdf")},
        )
    assert response.status_code == expected_status
    assert not catalog.jobs


def test_upload_rejects_oversized_pdf() -> None:
    owner_id = uuid4()
    registry = RecordingOwnerRegistry()
    catalog = InMemoryCatalog()
    app = create_local_app(
        str(owner_id),
        registry,
        DocumentService(catalog, LocalFileStore(Path("unused"))),
    )
    content = b"%PDF-" + b"x" * (25 * 1024 * 1024 + 1)
    with TestClient(app) as client:
        response = client.post(
            "/documents",
            files={"upload": ("large.pdf", BytesIO(content), "application/pdf")},
        )
    assert response.status_code == 413
    assert not catalog.jobs


def test_concurrent_duplicate_result_removes_staged_file() -> None:
    class ConflictCatalog(InMemoryCatalog):
        def create_queued(
            self, owner_id: UUID, storage_key: str, filename: str, sha256: str
        ) -> tuple[UUID, str, bool]:
            del owner_id, storage_key, filename, sha256
            return uuid4(), "ready", False

    with TemporaryDirectory() as temporary_directory:
        files = LocalFileStore(Path(temporary_directory))
        service = DocumentService(ConflictCatalog(), files)
        result = service.register(
            uuid4(), "sample.pdf", BytesIO(b"%PDF-1.7 content"), 1024
        )
        assert result.status == "ready"
        assert not result.created
        assert list(Path(temporary_directory).iterdir()) == []
