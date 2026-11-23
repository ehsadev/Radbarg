import json
from collections.abc import Sequence

import pytest

from answers.application import (
    AnsweredAnswer,
    AnswerProvider,
    GenerationContext,
    InsufficientEvidence,
    InvalidProviderOutput,
    ProviderTimeout,
    answer_question,
    select_context,
)
from ingestion.pdf import ExtractedDocument, PageText
from retrieval.service import SearchHit, search_documents


class FixtureEmbedder:
    def count_passage_tokens(self, text: str) -> int:
        return len(text.split()) + 1

    def embed_query(self, text: str) -> Sequence[float]:
        return (1.0, 0.0)

    def embed_passages(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        return [(1.0, 0.0) for _ in texts]


def sample_hits() -> list[SearchHit]:
    documents = [
        ExtractedDocument("doc-a", "a.pdf", (PageText(2, "Alpha fact."),), ()),
        ExtractedDocument("doc-b", "b.pdf", (PageText(4, "Beta fact."),), ()),
    ]
    return search_documents(documents, "question", FixtureEmbedder(), top_k=2)


class FakeProvider(AnswerProvider):
    def __init__(self, raw: str | Exception) -> None:
        self.raw = raw

    def generate(self, context: GenerationContext) -> str:
        if isinstance(self.raw, Exception):
            raise self.raw
        return self.raw

    def count_prompt_tokens(self, system: str, user: str) -> int:
        # Deterministic model substitute: words plus fixed chat framing.
        return len(system.split()) + len(user.split()) + 4


def raw(answer: str, ids: list[str], insufficient: bool = False) -> str:
    return json.dumps(
        {
            "answer": answer,
            "insufficient_evidence": insufficient,
            "citation_ids": ids,
        }
    )


def test_answer_resolves_file_and_physical_page_citation() -> None:
    hits = sample_hits()
    provider = FakeProvider(raw("Alpha is a fact.", [hits[0].chunk.chunk_id]))

    result = answer_question(
        "question", hits, provider, max_tokens=200, reserved_output_tokens=10
    )

    assert isinstance(result, AnsweredAnswer)
    assert result.answer == "Alpha is a fact."
    assert [(s.document_name, s.page_number, s.excerpt) for s in result.citations] == [
        ("a.pdf", 2, "Alpha fact.")
    ]


def test_multi_document_answer_resolves_both_sources() -> None:
    hits = sample_hits()
    provider = FakeProvider(raw("Both facts apply.", [h.chunk.chunk_id for h in hits]))

    result = answer_question(
        "question", hits, provider, max_tokens=200, reserved_output_tokens=10
    )

    assert isinstance(result, AnsweredAnswer)
    assert [(s.document_id, s.page_number) for s in result.citations] == [
        ("doc-a", 2),
        ("doc-b", 4),
    ]


def test_unanswerable_question_is_normal_insufficient_evidence() -> None:
    result = answer_question(
        "question",
        sample_hits(),
        FakeProvider(raw("", [], True)),
        max_tokens=200,
        reserved_output_tokens=10,
    )

    assert isinstance(result, InsufficientEvidence)


def test_unknown_citation_id_is_invalid_provider_output() -> None:
    with pytest.raises(InvalidProviderOutput, match="outside the supplied context"):
        answer_question(
            "question",
            sample_hits(),
            FakeProvider(raw("answer", ["unknown"])),
            max_tokens=200,
            reserved_output_tokens=10,
        )


def test_provider_timeout_is_distinct_from_abstention() -> None:
    with pytest.raises(ProviderTimeout, match="timed out"):
        answer_question(
            "question",
            sample_hits(),
            FakeProvider(ProviderTimeout("model provider timed out")),
            max_tokens=200,
            reserved_output_tokens=10,
        )


def test_context_respects_budget_and_preserves_source_ids() -> None:
    hits = sample_hits()
    selected = select_context(
        "q",
        hits,
        lambda system, user: len(system.split()) + len(user.split()),
        max_tokens=100,
    )
    assert selected.passages
    assert selected.token_count <= 100
    assert selected.token_count <= 100


def test_context_rejects_budget_too_small_for_question_and_instructions() -> None:
    with pytest.raises(ValueError, match="exceed generation token budget"):
        select_context(
            "a long question",
            [],
            lambda system, user: len(system.split()) + len(user.split()),
            max_tokens=1,
        )


def test_prompt_counter_receives_exact_messages_and_reserves_completion() -> None:
    hits = sample_hits()
    observed: list[tuple[str, str]] = []

    def counter(system: str, user: str) -> int:
        observed.append((system, user))
        return len(system.encode("utf-8")) + len(user.encode("utf-8")) + 40

    selected = select_context(
        "What about فارسی?", hits, counter, max_tokens=1000, reserved_output_tokens=64
    )
    assert observed
    assert observed[-1][0] == selected.system_message
    assert observed[-1][1] == selected.to_prompt()
    assert selected.token_count + 64 <= 1000
    assert "فارسی" in selected.to_prompt()


def test_multibyte_excerpt_is_budgeted_by_its_utf8_size() -> None:
    hits = sample_hits()
    observed_sizes: list[int] = []

    def counter(system: str, user: str) -> int:
        size = len(system.encode("utf-8")) + len(user.encode("utf-8")) + 40
        observed_sizes.append(size)
        return size

    # Count an otherwise identical large multibyte excerpt and verify that the
    # exact UTF-8 representation increases the measured prompt size.
    from dataclasses import replace

    long_hit = replace(hits[0], chunk=replace(hits[0].chunk, excerpt="سلام" * 100))
    select_context("q", [hits[0]], counter, max_tokens=20000)
    ascii_size = observed_sizes[-1]
    select_context("q", [long_hit], counter, max_tokens=20000)
    assert observed_sizes[-1] > ascii_size


def test_long_question_is_rejected_with_response_reservation() -> None:
    with pytest.raises(ValueError, match="question and instructions exceed"):
        select_context(
            "x" * 100,
            [],
            lambda system, user: len(system) + len(user) + 40,
            max_tokens=150,
            reserved_output_tokens=100,
        )
