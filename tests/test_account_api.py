from datetime import UTC, datetime
from unittest.mock import create_autospec
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from api.app import create_account_app
from conversations.service import ConversationService
from documents.http import SessionResolver
from documents.service import DocumentDeletionService, DocumentRecord, DocumentService


@pytest.mark.parametrize(
    "origin,expected",
    [(None, 403), ("https://other.test", 403), ("https://radbarg.test", 204)],
)
def test_cookie_mutations_require_configured_origin(
    origin: str | None, expected: int
) -> None:
    owner = uuid4()
    document = uuid4()
    sessions = create_autospec(SessionResolver, instance=True)
    sessions.resolve_session.return_value = owner
    deletion = create_autospec(DocumentDeletionService, instance=True)
    deletion.delete.return_value = True
    app = create_account_app(
        sessions,
        create_autospec(DocumentService, instance=True),
        create_autospec(ConversationService, instance=True),
        deletion,
        browser_origin="https://radbarg.test",
    )
    with TestClient(app, base_url="https://radbarg.test") as client:
        client.cookies.set("radbarg_session", "cookie-token")
        response = client.delete(
            f"/documents/{document}", headers={"Origin": origin} if origin else {}
        )
    assert response.status_code == expected
    if expected == 204:
        deletion.delete.assert_called_once_with(owner, document)
    else:
        deletion.delete.assert_not_called()


def test_account_api_uses_only_the_active_session_for_resource_ownership() -> None:
    owner = uuid4()
    other = uuid4()
    document_id = uuid4()
    conversation_id = uuid4()

    class Sessions:
        def resolve_session(self, token: str, now: datetime) -> UUID | None:
            return {"owner": owner, "other": other}.get(token)

    def get_document(account_id: UUID, identifier: UUID) -> DocumentRecord | None:
        if account_id == owner and identifier == document_id:
            return DocumentRecord(document_id, "owned.pdf", "ready", datetime.now(UTC))
        return None

    documents = create_autospec(DocumentService, instance=True)
    documents.get_owned.side_effect = get_document
    conversations = create_autospec(ConversationService, instance=True)
    conversations.history.side_effect = lambda account_id, identifier, limit: (
        [] if account_id == owner and identifier == conversation_id else None
    )
    deletion = create_autospec(DocumentDeletionService, instance=True)
    deletion.delete.side_effect = lambda account_id, identifier: (
        account_id == owner and identifier == document_id
    )
    app = create_account_app(Sessions(), documents, conversations, deletion)
    document_url = f"/documents/{document_id}"
    messages_url = f"/conversations/{conversation_id}/messages"
    owner_header = {"Authorization": "Bearer owner"}
    other_header = {"Authorization": "Bearer other"}

    with TestClient(app) as client:
        missing = client.get(document_url, params={"owner_id": str(owner)})
        assert missing.status_code == 401
        assert missing.headers["WWW-Authenticate"] == "Bearer"
        assert (
            client.get(
                messages_url, headers={"Authorization": "Bearer expired"}
            ).status_code
            == 401
        )
        documents.get_owned.assert_not_called()
        conversations.history.assert_not_called()

        assert client.get(document_url, headers=owner_header).status_code == 200
        assert client.get(messages_url, headers=owner_header).status_code == 200
        assert client.get(document_url, headers=other_header).status_code == 404
        assert client.get(messages_url, headers=other_header).status_code == 404
        assert client.delete(document_url, headers=other_header).status_code == 404
        deletion.delete.assert_called_once_with(other, document_id)
