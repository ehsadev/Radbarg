"""PostgreSQL adapter for owner-scoped conversation records."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from answers.application import SourcePassage
from conversations.service import (
    AnswerTurn,
    ConversationRecord,
    MessageRecord,
)
from documents.adapters.models import (
    CitationRow,
    ConversationRow,
    DocumentRow,
    MessageRow,
)


class PostgresConversationRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def create(self, owner_id: UUID, title: str) -> ConversationRecord:
        row = ConversationRow(id=uuid4(), owner_id=owner_id, title=title)
        with Session(self._engine) as session, session.begin():
            session.add(row)
            session.flush()
            return self._conversation(row)

    def list_owned(self, owner_id: UUID, limit: int) -> tuple[ConversationRecord, ...]:
        with Session(self._engine) as session:
            rows = session.scalars(
                select(ConversationRow)
                .where(ConversationRow.owner_id == owner_id)
                .order_by(ConversationRow.updated_at.desc(), ConversationRow.id.desc())
                .limit(limit)
            )
            return tuple(self._conversation(row) for row in rows)

    def get_messages(
        self, owner_id: UUID, conversation_id: UUID, limit: int
    ) -> tuple[MessageRecord, ...] | None:
        with Session(self._engine) as session:
            exists = session.scalar(
                select(ConversationRow.id).where(
                    ConversationRow.id == conversation_id,
                    ConversationRow.owner_id == owner_id,
                )
            )
            if exists is None:
                return None
            rows = list(
                session.scalars(
                    select(MessageRow)
                    .where(MessageRow.conversation_id == conversation_id)
                    .order_by(MessageRow.created_at.desc(), MessageRow.id.desc())
                    .limit(limit)
                )
            )
            return tuple(
                self._message(session, owner_id, row) for row in reversed(rows)
            )

    def append_turn(
        self,
        owner_id: UUID,
        conversation_id: UUID,
        question: str,
        answer: AnswerTurn,
    ) -> tuple[MessageRecord, MessageRecord] | None:
        now = datetime.now(UTC)
        with Session(self._engine) as session, session.begin():
            conversation = session.scalar(
                select(ConversationRow)
                .where(
                    ConversationRow.id == conversation_id,
                    ConversationRow.owner_id == owner_id,
                )
                .with_for_update()
            )
            if conversation is None:
                return None
            user_message = MessageRow(
                id=uuid4(),
                conversation_id=conversation_id,
                role="user",
                content=question,
                created_at=now,
            )
            assistant_message = MessageRow(
                id=uuid4(),
                conversation_id=conversation_id,
                role="assistant",
                content=answer.content,
                status=answer.status,
                created_at=now + timedelta(microseconds=1),
            )
            session.add_all([user_message, assistant_message])
            session.flush()
            for source in answer.citations:
                document_id = UUID(source.document_id)
                is_present = session.scalar(
                    select(DocumentRow.id).where(
                        DocumentRow.id == document_id,
                        DocumentRow.owner_id == owner_id,
                        DocumentRow.status == "ready",
                    )
                )
                session.add(
                    CitationRow(
                        id=uuid4(),
                        message_id=assistant_message.id,
                        document_id=document_id if is_present is not None else None,
                        source_document_id=document_id,
                        chunk_id=source.chunk_id,
                        document_name=source.document_name,
                        page_number=source.page_number,
                        excerpt=source.excerpt,
                        provenance=source.provenance,
                    )
                )
            conversation.updated_at = now
            session.flush()
            return (
                self._message(session, owner_id, user_message),
                self._message(session, owner_id, assistant_message),
            )

    def _conversation(self, row: ConversationRow) -> ConversationRecord:
        return ConversationRecord(row.id, row.title, row.created_at, row.updated_at)

    def _message(
        self, session: Session, owner_id: UUID, row: MessageRow
    ) -> MessageRecord:
        citations = list(
            session.scalars(select(CitationRow).where(CitationRow.message_id == row.id))
        )
        passages = tuple(
            SourcePassage(
                chunk_id=citation.chunk_id,
                document_id=str(citation.source_document_id),
                document_name=citation.document_name,
                page_number=citation.page_number,
                excerpt=citation.excerpt,
                provenance=citation.provenance,
            )
            for citation in citations
        )
        return MessageRecord(
            id=row.id,
            role=row.role,
            content=row.content,
            status=row.status,
            created_at=row.created_at,
            citations=passages,
            citations_available=tuple(
                citation.document_id is not None
                and session.scalar(
                    select(DocumentRow.id).where(
                        DocumentRow.id == citation.document_id,
                        DocumentRow.owner_id == owner_id,
                        DocumentRow.status == "ready",
                    )
                )
                is not None
                for citation in citations
            ),
        )
