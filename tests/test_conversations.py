import json
from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from answers.application import AnswerProvider, GenerationContext, SourcePassage
from api.app import create_local_app
from conversations.answering import PersistentRagAnswerer
from conversations.service import (
    AnswerTurn,
    ConversationRecord,
    ConversationService,
    MessageRecord,
)
from retrieval.service import StoredSearchHit


def test_follow_up_uses_history_for_search_and_returns_supported_citation() -> None:
    owner_id = uuid4()
    source = StoredSearchHit(
        "doc-1:2:0:15", "doc-1", "source.pdf", 2, "The limit is 6.", 0.9
    )

    class Embedder:
        query: str = ""

        def count_passage_tokens(self, text: str) -> int:
            return len(text.split())

        def embed_query(self, text: str) -> Sequence[float]:
            self.query = text
            return (0.0, 1.0) if "six" in text else (1.0, 0.0)

        def embed_passages(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
            del texts
            return ()

    class Index:
        def search_ready(
            self, owner: str, query_vector: Sequence[float], top_k: int
        ) -> Sequence[StoredSearchHit]:
            assert owner == str(owner_id)
            assert tuple(query_vector) == (0.0, 1.0)
            assert top_k == 5
            return [source]

    class Provider(AnswerProvider):
        def generate(self, context: GenerationContext) -> str:
            assert "assistant: It is six." in context.user_message
            assert "Current question: Why?" in context.user_message
            return json.dumps(
                {
                    "answer": "Because that is the stated limit.",
                    "insufficient_evidence": False,
                    "citation_ids": [source.chunk_id],
                }
            )

    embedder = Embedder()
    answerer = PersistentRagAnswerer(
        embedder, Index(), Provider(), max_tokens=10000, reserved_output_tokens=100
    )
    prior = (
        MessageRecord(
            uuid4(), "assistant", "It is six.", "complete", datetime.now(UTC)
        ),
    )

    answer = answerer.answer(owner_id, prior, "Why?")

    assert "assistant: It is six." in embedder.query
    assert answer == AnswerTurn(
        "Because that is the stated limit.",
        "complete",
        (SourcePassage("doc-1:2:0:15", "doc-1", "source.pdf", 2, "The limit is 6."),),
    )


def test_conversation_service_validates_limits_and_owner_scope() -> None:
    owner_id = uuid4()
    conversation = ConversationRecord(
        uuid4(), "title", datetime.now(UTC), datetime.now(UTC)
    )

    class Repository:
        def create(self, owner: object, title: str) -> ConversationRecord:
            del owner, title
            return conversation

        def list_owned(
            self, owner: object, limit: int
        ) -> tuple[ConversationRecord, ...]:
            del owner, limit
            return (conversation,)

        def get_messages(
            self, owner: object, conversation_id: object, limit: int
        ) -> tuple[MessageRecord, ...] | None:
            del owner, limit
            return () if conversation_id == conversation.id else None

        def append_turn(
            self,
            owner: object,
            conversation_id: object,
            question: str,
            answer: AnswerTurn,
        ) -> None:
            del owner, conversation_id, question, answer
            return None

    class Answerer:
        def answer(
            self, owner: object, prior: tuple[MessageRecord, ...], question: str
        ) -> AnswerTurn:
            del owner, prior, question
            pytest.fail("answering must not run for an absent conversation")

    service = ConversationService(Repository(), Answerer())
    assert service.create(owner_id, "  ").title == "title"
    assert service.list_owned(owner_id, 10) == (conversation,)
    assert service.ask(owner_id, uuid4(), "question") is None
    with pytest.raises(ValueError):
        service.list_owned(owner_id, 0)
    with pytest.raises(ValueError):
        service.ask(owner_id, conversation.id, "   ")


def test_conversation_http_routes_create_and_persist_a_cited_turn() -> None:
    owner_id = uuid4()
    source = SourcePassage("chunk-1", "document-1", "source.pdf", 2, "Evidence.")

    class Registry:
        def ensure_local_owner(self, configured_owner: object) -> None:
            assert configured_owner == owner_id

    class Repository:
        record = ConversationRecord(
            uuid4(), "Question", datetime.now(UTC), datetime.now(UTC)
        )
        messages: tuple[MessageRecord, ...] = ()

        def create(self, configured_owner: object, title: str) -> ConversationRecord:
            assert configured_owner == owner_id
            return ConversationRecord(
                self.record.id, title, self.record.created_at, self.record.updated_at
            )

        def list_owned(
            self, configured_owner: object, limit: int
        ) -> tuple[ConversationRecord, ...]:
            assert configured_owner == owner_id and limit > 0
            return (self.record,)

        def get_messages(
            self, configured_owner: object, conversation_id: object, limit: int
        ) -> tuple[MessageRecord, ...] | None:
            assert configured_owner == owner_id and limit > 0
            return self.messages if conversation_id == self.record.id else None

        def append_turn(
            self,
            configured_owner: object,
            conversation_id: object,
            question: str,
            answer: AnswerTurn,
        ) -> tuple[MessageRecord, MessageRecord] | None:
            assert configured_owner == owner_id
            if conversation_id != self.record.id:
                return None
            now = datetime.now(UTC)
            user = MessageRecord(uuid4(), "user", question, "complete", now)
            assistant = MessageRecord(
                uuid4(),
                "assistant",
                answer.content,
                answer.status,
                now,
                answer.citations,
                (True,) * len(answer.citations),
            )
            self.messages = (user, assistant)
            return user, assistant

    class Answerer:
        def answer(
            self,
            configured_owner: object,
            prior_messages: tuple[MessageRecord, ...],
            question: str,
        ) -> AnswerTurn:
            assert configured_owner == owner_id
            assert prior_messages == ()
            assert question == "Question?"
            return AnswerTurn("Grounded answer", "complete", (source,))

    repository = Repository()
    service = ConversationService(repository, Answerer())
    app = create_local_app(str(owner_id), Registry(), conversation_service=service)

    with TestClient(app) as client:
        created = client.post("/conversations", json={"title": "Question"})
        assert created.status_code == 201
        conversation_id = created.json()["id"]
        asked = client.post(
            f"/conversations/{conversation_id}/messages",
            json={"content": "Question?"},
        )
        assert asked.status_code == 200
        messages = asked.json()["messages"]
        assert [message["role"] for message in messages] == ["user", "assistant"]
        assert messages[1]["content"] == "Grounded answer"
        assert messages[1]["citations"] == [
            {
                "chunk_id": "chunk-1",
                "document_id": "document-1",
                "document_name": "source.pdf",
                "page_number": 2,
                "excerpt": "Evidence.",
                "provenance": "native",
                "available": True,
            }
        ]
