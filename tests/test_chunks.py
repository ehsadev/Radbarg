import json
from pathlib import Path

from ingestion.chunks import chunk_document, normalize_for_search
from ingestion.pdf import ExtractedDocument, PageText, extract_pdf

CORPUS = Path(__file__).resolve().parents[1] / "data" / "m1"


def test_normalize_search_mixed_script_without_losing_word_boundaries() -> None:
    assert normalize_for_search("  كلاس\u200cهاي\nPDF ﻓﺮﻡ ٢۱\u200f ﬂoor  ") == (
        "کلاس های PDF فرم 21 floor"
    )


def test_chunks_obey_budget_overlap_and_raw_page_offsets() -> None:
    document = ExtractedDocument(
        "one",
        "sample.pdf",
        (PageText(2, "one\n two three four five"), PageText(4, "يك\u200cجا")),
        (),
    )

    def count_tokens(text: str) -> int:
        return len(text.split()) + 4  # E5 role prefix and special tokens

    chunks = list(chunk_document(document, count_tokens, max_tokens=7, overlap_words=1))

    assert [chunk.search_text for chunk in chunks] == [
        "one two three",
        "three four five",
        "یک جا",
    ]
    pages = {page.page_number: page.raw_text for page in document.pages}
    for chunk in chunks:
        assert chunk.document_id == document.document_id
        assert chunk.excerpt == pages[chunk.page_number][chunk.start : chunk.end]
        assert count_tokens(chunk.search_text) <= 7
    assert [chunk.page_number for chunk in chunks] == [2, 2, 4]
    assert len({chunk.chunk_id for chunk in chunks}) == len(chunks)


def test_chunk_splits_an_overlong_word_without_dropping_text() -> None:
    document = ExtractedDocument("one", "sample.pdf", (PageText(1, "abcdefghij"),), ())

    def count_tokens(text: str) -> int:
        return len(text) + 4

    chunks = list(chunk_document(document, count_tokens, max_tokens=8))

    assert [chunk.excerpt for chunk in chunks] == ["abcd", "efgh", "ij"]


def test_sample_manifest_and_evidence_match_extracted_pages() -> None:
    manifest = json.loads((CORPUS / "manifest.json").read_text(encoding="utf-8"))
    pages: dict[tuple[str, int], str] = {}
    for entry in manifest["documents"]:
        document = extract_pdf(CORPUS / entry["path"])
        assert document.document_id == entry["document_id"] == entry["sha256"]
        for page in document.pages:
            pages[document.document_id, page.page_number] = normalize_for_search(
                page.raw_text
            )

    for line in (CORPUS / "cases.jsonl").read_text(encoding="utf-8").splitlines():
        case = json.loads(line)
        for evidence in case["evidence"]:
            page_text = pages[evidence["document_id"], evidence["page_number"]]
            assert normalize_for_search(evidence["excerpt"]) in page_text, case["id"]
