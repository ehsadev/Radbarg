"""Extract text from local PDFs while keeping physical page numbers."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Literal

import pymupdf

type PdfErrorKind = Literal[
    "unreadable_file", "invalid_pdf", "encrypted_pdf", "empty_pdf", "ocr_required"
]


class PdfError(ValueError):
    def __init__(self, kind: PdfErrorKind, path: Path, message: str) -> None:
        super().__init__(f"{path}: {message}")
        self.kind = kind


@dataclass(frozen=True)
class PageText:
    page_number: int
    raw_text: str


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


def extract_pdf(path: Path) -> ExtractedDocument:
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise PdfError("unreadable_file", path, "cannot read file") from exc

    pages: list[PageText] = []
    skipped: list[SkippedPage] = []
    try:
        with pymupdf.open(stream=data) as pdf:  # type: ignore[no-untyped-call]
            if not pdf.is_pdf:
                raise PdfError("invalid_pdf", path, "expected a PDF file")
            if pdf.needs_pass or (pdf.metadata or {}).get("encryption"):
                raise PdfError("encrypted_pdf", path, "encrypted PDF")

            for page_number, page in enumerate(pdf, start=1):
                raw_text = page.get_text("text")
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
            raise PdfError(
                "ocr_required", path, "no extractable text; PDF may need OCR"
            )
        raise PdfError("empty_pdf", path, "PDF has no extractable text")

    return ExtractedDocument(
        sha256(data).hexdigest(), path.name, tuple(pages), tuple(skipped)
    )
