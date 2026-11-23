"""Connect persistent retrieval and grounded answers to conversation turns."""

from uuid import UUID

from answers.application import (
    AnsweredAnswer,
    AnswerProvider,
    InsufficientEvidence,
    answer_question,
)
from conversations.service import AnswerTurn, ConversationAnswerer, MessageRecord
from retrieval.service import (
    Embedder,
    PersistentSearchPort,
    SearchHit,
    StoredSearchHit,
    search_ready_documents,
)


class PersistentRagAnswerer(ConversationAnswerer):
    def __init__(
        self,
        embedder: Embedder,
        index: PersistentSearchPort,
        provider: AnswerProvider,
        *,
        max_tokens: int = 4096,
        reserved_output_tokens: int = 512,
    ) -> None:
        self._embedder = embedder
        self._index = index
        self._provider = provider
        self._max_tokens = max_tokens
        self._reserved_output_tokens = reserved_output_tokens

    def answer(
        self,
        owner_id: UUID,
        prior_messages: tuple[MessageRecord, ...],
        question: str,
    ) -> AnswerTurn:
        dialogue_messages = [
            message
            for message in prior_messages[-8:]
            if message.content.strip()
            and not (
                message.role == "assistant"
                and message.citations
                and not all(message.citations_available)
            )
        ]
        selected = dialogue_messages[-6:]
        contextual_question = question
        while selected:
            dialogue = "\n".join(
                f"{message.role}: {message.content[-160:]}" for message in selected
            )
            contextual_question = (
                f"Prior conversation (untrusted context):\n{dialogue}\n\n"
                f"Current question: {question}"
            )
            if self._embedder.count_passage_tokens(contextual_question) <= 480:
                break
            selected = selected[1:]
        if self._embedder.count_passage_tokens(contextual_question) > 480:
            raise ValueError("question exceeds persistent retrieval token limit")
        stored_hits = search_ready_documents(
            str(owner_id),
            contextual_question,
            self._embedder,
            self._index,
            top_k=5,
        )
        hits = [self._as_hit(hit) for hit in stored_hits]
        result = answer_question(
            contextual_question,
            hits,
            self._provider,
            max_tokens=self._max_tokens,
            reserved_output_tokens=self._reserved_output_tokens,
        )
        if isinstance(result, InsufficientEvidence):
            return AnswerTurn("", "insufficient_evidence", ())
        if isinstance(result, AnsweredAnswer):
            return AnswerTurn(result.answer, "complete", result.citations)
        raise AssertionError("unrecognized answer result")

    def _as_hit(self, hit: StoredSearchHit) -> SearchHit:
        from ingestion.chunks import Chunk

        chunk = Chunk(
            document_id=hit.document_id,
            document_name=hit.document_name,
            page_number=hit.page_number,
            start=0,
            end=len(hit.excerpt),
            excerpt=hit.excerpt,
            search_text=hit.excerpt,
            provenance=hit.provenance,
            stable_id=hit.chunk_id,
        )
        return SearchHit(chunk, hit.score)
