from datetime import UTC, datetime
from unittest.mock import create_autospec
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from api.app import create_account_app
from conversations.service import ConversationService
from documents.service import DocumentDeletionService, DocumentRecord, DocumentService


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
