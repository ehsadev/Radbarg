"""Extract text from local PDFs while keeping physical page numbers."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Literal

import pymupdf

type PdfErrorKind = Literal[
    "unreadable_file",
    "invalid_pdf",
    "encrypted_pdf",
    "empty_pdf",
    "ocr_required",
    "page_limit",
    "extracted_text_limit",
]


class PdfError(ValueError):
    def __init__(self, kind: PdfErrorKind, path: Path, message: str) -> None:
        super().__init__(f"{path}: {message}")
        self.kind = kind


@dataclass(frozen=True)
class PageText:
    page_number: int
    raw_text: str
    provenance: Literal["native", "ocr"] = "native"


@dataclass(frozen=True)
class SkippedPage:
    page_number: int
    reason: Literal["no_text", "ocr_required"]


@dataclass(frozen=True)
class ExtractedDocument:
    document_id: str
    document_name: str
    pages: tuple[PageText, ...]
    skipped_pages: tuple[SkippedPage, ...]


def extract_pdf(
    path: Path, *, max_pages: int | None = None, max_text_chars: int | None = None
) -> ExtractedDocument:
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise PdfError("unreadable_file", path, "cannot read file") from exc

    return extract_pdf_bytes(
        data, path.name, max_pages=max_pages, max_text_chars=max_text_chars
    )


def extract_pdf_bytes(
    data: bytes,
    filename: str,
    *,
    max_pages: int | None = None,
    max_text_chars: int | None = None,
    allow_ocr_only: bool = False,
) -> ExtractedDocument:
    """Extract from stored bytes without exposing a filesystem path to callers."""
    path = Path(filename)

    pages: list[PageText] = []
    skipped: list[SkippedPage] = []
    try:
        with pymupdf.open(stream=data) as pdf:  # type: ignore[no-untyped-call]
            if not pdf.is_pdf:
                raise PdfError("invalid_pdf", path, "expected a PDF file")
            if pdf.needs_pass or (pdf.metadata or {}).get("encryption"):
                raise PdfError("encrypted_pdf", path, "encrypted PDF")
            if max_pages is not None and pdf.page_count > max_pages:
                raise PdfError("page_limit", path, "PDF exceeds page limit")

            extracted_chars = 0
            for page_number, page in enumerate(pdf, start=1):
                raw_text = page.get_text("text")
                extracted_chars += len(raw_text)
                if max_text_chars is not None and extracted_chars > max_text_chars:
                    raise PdfError(
                        "extracted_text_limit", path, "PDF exceeds extracted text limit"
                    )
                if raw_text.strip():
                    pages.append(PageText(page_number, raw_text))
                else:
                    reason: Literal["ocr_required", "no_text"] = (
                        "ocr_required" if page.get_image_info() else "no_text"
                    )
                    skipped.append(SkippedPage(page_number, reason))
    except (pymupdf.FileDataError, pymupdf.EmptyFileError, RuntimeError) as exc:
        raise PdfError("invalid_pdf", path, "could not parse PDF") from exc

    if not pages:
        if any(page.reason == "ocr_required" for page in skipped):
            if allow_ocr_only:
                return ExtractedDocument(
                    sha256(data).hexdigest(), filename, (), tuple(skipped)
                )
            raise PdfError(
                "ocr_required", path, "no extractable text; PDF may need OCR"
            )
        raise PdfError("empty_pdf", path, "PDF has no extractable text")

    return ExtractedDocument(
        sha256(data).hexdigest(), filename, tuple(pages), tuple(skipped)
    )
