from collections.abc import Sequence

import pytest

from radbarg.pdf import ExtractedDocument, PageText
from radbarg.retrieval import search_documents


class FixtureEmbedder:
    def count_passage_tokens(self, text: str) -> int:
        return len(text.split()) + 4

    def embed_query(self, text: str) -> Sequence[float]:
        assert text == "کدام PDF"
        return (2.0, 0.0)

    def embed_passages(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        assert list(texts) == ["English", "یک جا", "negative"]
        return [(8.0, 6.0), (1.0, 0.0), (-2.0, 0.0)]


class DeduplicatingEmbedder:
    def count_passage_tokens(self, text: str) -> int:
        return len(text.split()) + 4

    def embed_query(self, text: str) -> Sequence[float]:
        return (1.0, 0.0)

    def embed_passages(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        assert list(texts) == ["duplicate", "other"]
        return [(1.0, 0.0), (0.9, 0.1)]


def test_search_ranks_by_cosine_and_keeps_source_metadata() -> None:
    documents = [
        ExtractedDocument("en", "en.pdf", (PageText(1, "English"),), ()),
        ExtractedDocument(
            "fa", "fa.pdf", (PageText(3, "يك\u200cجا"), PageText(5, "negative")), ()
        ),
    ]

    hits = search_documents(documents, "  كدام PDF  ", FixtureEmbedder(), top_k=2)

    assert [hit.score for hit in hits] == pytest.approx([1.0, 0.8])
    assert [hit.chunk.document_id for hit in hits] == ["fa", "en"]
    assert [hit.chunk.document_name for hit in hits] == ["fa.pdf", "en.pdf"]
    assert [hit.chunk.page_number for hit in hits] == [3, 1]
    assert hits[0].chunk.excerpt == "يك\u200cجا"


def test_search_deduplicates_same_document_id_across_different_names() -> None:
    duplicate_a = ExtractedDocument(
        "same-sha256", "original.pdf", (PageText(1, "duplicate"),), ()
    )
    duplicate_b = ExtractedDocument(
        "same-sha256", "renamed-copy.pdf", (PageText(1, "duplicate"),), ()
    )
    other = ExtractedDocument("other-sha256", "other.pdf", (PageText(1, "other"),), ())

    hits = search_documents(
        [duplicate_a, duplicate_b, other], "question", DeduplicatingEmbedder(), top_k=2
    )

    assert [hit.chunk.document_name for hit in hits] == ["original.pdf", "other.pdf"]
