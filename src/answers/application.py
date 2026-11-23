"""Ground answers in bounded retrieved passages and resolve their citations."""

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from retrieval.service import SearchHit


class AnswerError(Exception):
    """Base class for generation failures, distinct from normal abstention."""


class ProviderError(AnswerError):
    """Provider request or response failed."""


class ProviderTimeout(ProviderError):
    """Provider did not respond within the configured timeout."""


class ProviderHTTPError(ProviderError):
    """An upstream HTTP failure without its response body."""

    def __init__(self, status: int) -> None:
        super().__init__(f"model provider returned HTTP {status}")
        self.status = status


class InvalidProviderOutput(ProviderError):
    """Provider returned malformed or semantically invalid output."""


@dataclass(frozen=True)
class SourcePassage:
    chunk_id: str
    document_id: str
    document_name: str
    page_number: int
    excerpt: str
    provenance: str = "native"


@dataclass(frozen=True)
class AnsweredAnswer:
    answer: str
    citations: tuple[SourcePassage, ...]


@dataclass(frozen=True)
class InsufficientEvidence:
    """Normal abstention result; no answer or citations are present."""


AnswerResult = AnsweredAnswer | InsufficientEvidence
PromptCounter = Callable[[str, str], int]

SYSTEM_INSTRUCTION = (
    "Return only a JSON object with exactly the keys answer (string), "
    "insufficient_evidence (boolean), citation_ids (array of strings). "
    "Use only supplied excerpts; cite chunk_id values. If evidence is "
    "insufficient, set insufficient_evidence=true, answer empty and citations empty."
)


@dataclass(frozen=True)
class GenerationContext:
    question: str
    passages: tuple[SourcePassage, ...]
    token_count: int
    user_message: str
    system_message: str

    def to_prompt(self) -> str:
        """Serialize exactly the user message sent to the provider."""
        return self.user_message


def select_context(
    question: str,
    hits: Sequence[SearchHit],
    count_tokens: PromptCounter,
    *,
    max_tokens: int,
    reserved_output_tokens: int = 0,
) -> GenerationContext:
    """Fit whole ranked passages under budget; never alter citation excerpts."""
    if not question.strip():
        raise ValueError("question must contain text")
    if (
        max_tokens < 1
        or reserved_output_tokens < 0
        or reserved_output_tokens >= max_tokens
    ):
        raise ValueError("max_tokens must exceed the non-negative output reservation")

    selected: list[SourcePassage] = []

    def prompt_count(passages: Sequence[SourcePassage]) -> int:
        serialized = [
            {
                "chunk_id": source.chunk_id,
                "document_id": source.document_id,
                "document_name": source.document_name,
                "page_number": source.page_number,
                "excerpt": source.excerpt,
                "provenance": source.provenance,
            }
            for source in passages
        ]
        user = json.dumps(
            {"question": question, "passages": serialized}, ensure_ascii=False
        )
        return count_tokens(SYSTEM_INSTRUCTION, user)

    input_budget = max_tokens - reserved_output_tokens
    base_count = prompt_count(selected)
    if base_count > input_budget:
        raise ValueError("question and instructions exceed generation token budget")
    seen: set[str] = set()
    for hit in hits:
        chunk = hit.chunk
        source = SourcePassage(
            chunk.chunk_id,
            chunk.document_id,
            chunk.document_name,
            chunk.page_number,
            chunk.excerpt,
            chunk.provenance,
        )
        if source.chunk_id in seen:
            continue
        candidate = [*selected, source]
        if prompt_count(candidate) <= input_budget:
            selected.append(source)
            seen.add(source.chunk_id)
    final_user = json.dumps(
        {
            "question": question,
            "passages": [
                {
                    "chunk_id": p.chunk_id,
                    "document_id": p.document_id,
                    "document_name": p.document_name,
                    "page_number": p.page_number,
                    "excerpt": p.excerpt,
                    "provenance": p.provenance,
                }
                for p in selected
            ],
        },
        ensure_ascii=False,
    )
    return GenerationContext(
        question,
        tuple(selected),
        prompt_count(selected),
        final_user,
        SYSTEM_INSTRUCTION,
    )


class AnswerProvider:
    """Provider boundary. Implementations return the provider's raw JSON text."""

    def generate(self, context: GenerationContext) -> str:
        raise NotImplementedError

    def count_prompt_tokens(self, system: str, user: str) -> int:
        """Count model input, including both exact message contents and framing."""
        return conservative_prompt_tokens(system, user)


def conservative_prompt_tokens(system: str, user: str) -> int:
    """Conservative model-agnostic upper bound for UTF-8 prompt token use.

    One token per UTF-8 byte safely upper-bounds ordinary text tokenizers;
    framing reserves 16 tokens per chat message and 8 for request-level fields.
    This may under-use a context window, but cannot rely on the E5 tokenizer.
    """
    return len(system.encode("utf-8")) + len(user.encode("utf-8")) + 40


def validate_answer(raw: str, context: GenerationContext) -> AnswerResult:
    try:
        value = json.loads(raw)
    except (json.JSONDecodeError, TypeError) as exc:
        raise InvalidProviderOutput("model output must be a JSON object") from exc
    if not isinstance(value, dict) or set(value) != {
        "answer",
        "insufficient_evidence",
        "citation_ids",
    }:
        raise InvalidProviderOutput(
            "model output must contain exactly answer, insufficient_evidence, citation_ids"
        )
    answer = value["answer"]
    insufficient = value["insufficient_evidence"]
    citation_ids = value["citation_ids"]
    if not isinstance(answer, str) or not isinstance(insufficient, bool):
        raise InvalidProviderOutput(
            "answer must be text and insufficient_evidence must be boolean"
        )
    if not isinstance(citation_ids, list) or any(
        not isinstance(item, str) for item in citation_ids
    ):
        raise InvalidProviderOutput("citation_ids must be an array of strings")
    if len(set(citation_ids)) != len(citation_ids):
        raise InvalidProviderOutput("citation_ids must not contain duplicates")
    if insufficient:
        if answer.strip() or citation_ids:
            raise InvalidProviderOutput(
                "abstention must have an empty answer and no citations"
            )
        return InsufficientEvidence()
    if not answer.strip():
        raise InvalidProviderOutput("answered result must contain answer text")
    source_by_id: Mapping[str, SourcePassage] = {
        p.chunk_id: p for p in context.passages
    }
    unknown = [item for item in citation_ids if item not in source_by_id]
    if unknown:
        raise InvalidProviderOutput("model cited a source outside the supplied context")
    if not citation_ids:
        raise InvalidProviderOutput(
            "answered result must cite at least one supplied source"
        )
    return AnsweredAnswer(
        answer.strip(), tuple(source_by_id[item] for item in citation_ids)
    )


def answer_question(
    question: str,
    hits: Sequence[SearchHit],
    provider: AnswerProvider,
    count_tokens: PromptCounter | None = None,
    *,
    max_tokens: int,
    reserved_output_tokens: int = 512,
) -> AnswerResult:
    counter = count_tokens or provider.count_prompt_tokens
    context = select_context(
        question,
        hits,
        counter,
        max_tokens=max_tokens,
        reserved_output_tokens=reserved_output_tokens,
    )
    if not context.passages:
        if hits:
            raise ValueError("no retrieved passage fits generation token budget")
        return InsufficientEvidence()
    return validate_answer(provider.generate(context), context)
