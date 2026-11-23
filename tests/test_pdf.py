from hashlib import sha256
from pathlib import Path

import pymupdf
import pytest

from ingestion.pdf import PdfError, extract_pdf

CORPUS = Path(__file__).resolve().parents[1] / "data" / "m1"


def test_extract_pdf_preserves_original_text_and_physical_pages() -> None:
    path = CORPUS / "fa-observatory.pdf"
    document = extract_pdf(path)

    assert document.document_id == sha256(path.read_bytes()).hexdigest()
    assert document.document_name == path.name
    assert [page.page_number for page in document.pages] == [1, 3]
    assert [(page.page_number, page.reason) for page in document.skipped_pages] == [
        (2, "no_text")
    ]
    with pymupdf.open(path) as pdf:  # type: ignore[no-untyped-call]
        assert [page.raw_text for page in document.pages] == [
            pdf[0].get_text("text"),
            pdf[2].get_text("text"),
        ]
    assert "Saba" in document.pages[0].raw_text


def test_extract_pdf_rejects_invalid_and_unreadable_files(tmp_path: Path) -> None:
    path = tmp_path / "invalid.pdf"
    with pytest.raises(PdfError) as error:
        extract_pdf(path)
    assert error.value.kind == "unreadable_file"

    path.write_bytes(b"invalid content")
    with pytest.raises(PdfError) as error:
        extract_pdf(path)
    assert error.value.kind == "invalid_pdf"


def test_extract_pdf_rejects_encrypted_pdf(tmp_path: Path) -> None:
    path = tmp_path / "encrypted.pdf"
    with pymupdf.open() as pdf:  # type: ignore[no-untyped-call]
        pdf.new_page().insert_text((72, 72), "Encrypted text")
        pdf.save(
            path,
            encryption=pymupdf.PDF_ENCRYPT_AES_256,  # type: ignore[attr-defined]
            user_pw="fixture",
        )

    with pytest.raises(PdfError) as error:
        extract_pdf(path)
    assert error.value.kind == "encrypted_pdf"


def test_extract_pdf_distinguishes_blank_pages_from_image_pages(tmp_path: Path) -> None:
    blank = tmp_path / "blank.pdf"
    scanned = tmp_path / "scanned.pdf"
    partial = tmp_path / "partial.pdf"
    with pymupdf.open() as pdf:  # type: ignore[no-untyped-call]
        page = pdf.new_page()
        pdf.save(blank)
        bounds = pymupdf.IRect(0, 0, 40, 40)  # type: ignore[no-untyped-call]
        pixmap = pymupdf.Pixmap(pymupdf.csRGB, bounds, False)  # type: ignore[no-untyped-call]
        pixmap.clear_with(100)  # type: ignore[no-untyped-call]
        page.insert_image(page.rect, pixmap=pixmap)
        pdf.save(scanned)
        pdf.new_page().insert_text((72, 72), "Extractable text")
        pdf.save(partial)

    with pytest.raises(PdfError) as error:
        extract_pdf(blank)
    assert error.value.kind == "empty_pdf"

    with pytest.raises(PdfError) as error:
        extract_pdf(scanned)
    assert error.value.kind == "ocr_required"

    result = extract_pdf(partial)
    assert result.pages[0].page_number == 2
    assert result.skipped_pages[0].reason == "ocr_required"
