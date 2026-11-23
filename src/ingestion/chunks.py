"""Normalize text for search and split it into page-local passages."""

import re
from bisect import bisect_left
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from unicodedata import normalize

from ingestion.pdf import ExtractedDocument, PageText

PASSAGE_TOKEN_BUDGET = 256
OVERLAP_WORDS = 24
_SEARCH_TRANSLATION = str.maketrans(
    "كيى٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹\u200c",
    "کیی01234567890123456789 ",
    "\u0640\u061c\u200d\u200e\u200f\ufeff"
    "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069",
)


def normalize_for_search(text: str) -> str:
    return " ".join(normalize("NFKC", text).translate(_SEARCH_TRANSLATION).split())


@dataclass(frozen=True)
class Chunk:
    document_id: str
    document_name: str
    page_number: int
    start: int
    end: int
    excerpt: str
    search_text: str
    provenance: str = "native"
    stable_id: str | None = None

    @property
    def chunk_id(self) -> str:
        return self.stable_id or (
            f"{self.document_id}:{self.page_number}:{self.start}:{self.end}"
        )


def chunk_document(
    document: ExtractedDocument,
    count_passage_tokens: Callable[[str], int],
    *,
    max_tokens: int = PASSAGE_TOKEN_BUDGET,
    overlap_words: int = OVERLAP_WORDS,
) -> Iterator[Chunk]:
    if max_tokens <= count_passage_tokens(""):
        raise ValueError("passage token budget must leave room for text")
    if overlap_words < 0:
        raise ValueError("overlap must be nonnegative")

    for page in document.pages:
        for start, end, search_text in _page_spans(
            page, count_passage_tokens, max_tokens, overlap_words
        ):
            yield Chunk(
                document.document_id,
                document.document_name,
                page.page_number,
                start,
                end,
                page.raw_text[start:end],
                search_text,
                page.provenance,
            )


def _page_spans(
    page: PageText,
    count_passage_tokens: Callable[[str], int],
    max_tokens: int,
    overlap_words: int,
) -> Iterator[tuple[int, int, str]]:
    text = page.raw_text
    words = list(re.finditer(r"\S+", text))
    word_index = 0
    start = words[0].start() if words else 0

    def exceeds_budget(end: int) -> bool:
        return count_passage_tokens(normalize_for_search(text[start:end])) > max_tokens

    while word_index < len(words):
        candidates = range(word_index, min(word_index + max_tokens, len(words)))
        fitting_words = bisect_left(
            candidates, True, key=lambda index: exceeds_budget(words[index].end())
        )
        if fitting_words:
            end = words[word_index + fitting_words - 1].end()
        else:
            # A long word or URL can exceed the budget on its own.
            offsets = range(start + 1, words[word_index].end() + 1)
            fitting_chars = bisect_left(offsets, True, key=exceeds_budget)
            if not fitting_chars:
                raise ValueError("passage token budget cannot fit the next character")
            end = start + fitting_chars

        search_text = normalize_for_search(text[start:end])
        if search_text:
            yield start, end, search_text

        if not fitting_words:
            start = end
            continue
        next_word = word_index + fitting_words
        if next_word == len(words):
            break
        word_index = max(word_index + 1, next_word - overlap_words)
        start = words[word_index].start()
