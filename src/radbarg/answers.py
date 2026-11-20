"""Ground answers in bounded retrieved passages and resolve their citations."""

import json
import logging
import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from radbarg.retrieval import SearchHit

logger = logging.getLogger(__name__)


class AnswerError(Exception):
    """Base class for generation failures, distinct from normal abstention."""


class ProviderError(AnswerError):
    """Provider request or response failed."""


class ProviderTimeout(ProviderError):
    """Provider did not respond within the configured timeout."""


class InvalidProviderOutput(ProviderError):
    """Provider returned malformed or semantically invalid output."""


@dataclass(frozen=True)
class SourcePassage:
    chunk_id: str
    document_id: str
    document_name: str
    page_number: int
    excerpt: str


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


@dataclass(frozen=True)
class OpenAICompatibleProvider(AnswerProvider):
    """Minimal configurable chat-completions HTTP adapter."""

    endpoint: str
    model: str
    api_key: str | None = None
    timeout_seconds: float = 30.0

    @classmethod
    def from_environment(cls) -> "OpenAICompatibleProvider":
        endpoint = os.environ.get(
            "RADBARG_LLM_ENDPOINT", "https://api.openai.com/v1/chat/completions"
        )
        model = os.environ.get("RADBARG_LLM_MODEL", "gpt-4o-mini")
        api_key = os.environ.get("RADBARG_LLM_API_KEY")
        timeout = float(os.environ.get("RADBARG_LLM_TIMEOUT", "30"))
        if timeout <= 0:
            raise ValueError("RADBARG_LLM_TIMEOUT must be positive")
        return cls(endpoint, model, api_key, timeout)

    def generate(self, context: GenerationContext) -> str:
        system = context.system_message
        user = context.to_prompt()
        payload = json.dumps(
            {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "response_format": {"type": "json_object"},
            }
        ).encode()
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        request = Request(self.endpoint, data=payload, headers=headers, method="POST")
        debug = os.environ.get("DEBUG", "").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        if debug:
            logging.basicConfig(
                level=logging.DEBUG, format="%(levelname)s: %(message)s"
            )
            logger.warning(
                "LLM request: endpoint=%s model=%s method=POST messages=%s "
                "prompt_bytes=%d api_key_configured=%s",
                self.endpoint,
                self.model,
                ["system", "user"],
                len(system.encode("utf-8")) + len(user.encode("utf-8")),
                bool(self.api_key),
            )
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                body = json.loads(response.read())
        except TimeoutError as exc:
            raise ProviderTimeout("model provider timed out") from exc
        except HTTPError as exc:
            if debug:
                try:
                    error_body = exc.read(8192).decode("utf-8", errors="replace")
                except OSError:
                    error_body = "<could not read response body>"
                logger.error(
                    "LLM HTTP error: status=%d reason=%s response_body=%s",
                    exc.code,
                    exc.reason,
                    error_body,
                )
            raise ProviderError(f"model provider returned HTTP {exc.code}") from exc
        except (URLError, OSError) as exc:
            if isinstance(exc, URLError) and isinstance(exc.reason, TimeoutError):
                raise ProviderTimeout("model provider timed out") from exc
            raise ProviderError("model provider request failed") from exc
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise InvalidProviderOutput(
                "provider returned invalid JSON envelope"
            ) from exc
        try:
            content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise InvalidProviderOutput(
                "provider response is missing message content"
            ) from exc
        if not isinstance(content, str):
            raise InvalidProviderOutput("provider message content must be text")
        return content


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
