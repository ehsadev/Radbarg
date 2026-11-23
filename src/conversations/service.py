"""Application use cases and contracts for conversations."""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from answers.application import SourcePassage


@dataclass(frozen=True)
class MessageRecord:
    id: UUID
    role: str
    content: str
    status: str
    created_at: datetime
    citations: tuple[SourcePassage, ...] = ()
    citations_available: tuple[bool, ...] = ()


@dataclass(frozen=True)
class ConversationRecord:
    id: UUID
    title: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class AnswerTurn:
    content: str
    status: str
    citations: tuple[SourcePassage, ...]


class ConversationRepository(Protocol):
    def create(self, owner_id: UUID, title: str) -> ConversationRecord: ...

    def list_owned(
        self, owner_id: UUID, limit: int
    ) -> tuple[ConversationRecord, ...]: ...

    def get_messages(
        self, owner_id: UUID, conversation_id: UUID, limit: int
    ) -> tuple[MessageRecord, ...] | None: ...

    def append_turn(
        self,
        owner_id: UUID,
        conversation_id: UUID,
        question: str,
        answer: AnswerTurn,
    ) -> tuple[MessageRecord, MessageRecord] | None: ...


class ConversationAnswerer(Protocol):
    def answer(
        self,
        owner_id: UUID,
        prior_messages: tuple[MessageRecord, ...],
        question: str,
    ) -> AnswerTurn: ...


class ConversationService:
    def __init__(
        self, repository: ConversationRepository, answerer: ConversationAnswerer
    ) -> None:
        self._repository = repository
        self._answerer = answerer

    def create(self, owner_id: UUID, title: str) -> ConversationRecord:
        title = " ".join(title.split())
        if not title:
            title = "New conversation"
        if len(title) > 200:
            raise ValueError("conversation title exceeds 200 characters")
        return self._repository.create(owner_id, title)

    def list_owned(self, owner_id: UUID, limit: int) -> tuple[ConversationRecord, ...]:
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        return self._repository.list_owned(owner_id, limit)

    def history(
        self, owner_id: UUID, conversation_id: UUID, limit: int = 100
    ) -> tuple[MessageRecord, ...] | None:
        if not 1 <= limit <= 200:
            raise ValueError("limit must be between 1 and 200")
        return self._repository.get_messages(owner_id, conversation_id, limit)

    def ask(
        self, owner_id: UUID, conversation_id: UUID, question: str
    ) -> tuple[MessageRecord, MessageRecord] | None:
        question = question.strip()
        if not question:
            raise ValueError("question must contain text")
        if len(question) > 8000:
            raise ValueError("question exceeds 8000 characters")
        history = self._repository.get_messages(owner_id, conversation_id, 40)
        if history is None:
            return None
        answer = self._answerer.answer(owner_id, history, question)
        return self._repository.append_turn(owner_id, conversation_id, question, answer)
