from io import BytesIO
from pathlib import Path
from uuid import uuid4

import pymupdf

from documents.adapters.files import LocalFileStore
from documents.adapters.ingestion import StoredPdfExtractor
from ingestion.worker import IngestionJob


class FakeRecognizer:
    def recognize(self, png: bytes, languages: tuple[str, ...]) -> str:
        assert png.startswith(b"\x89PNG\r\n\x1a\n")
        assert languages == ("fas", "eng")
        return "Persian scanned page"


def test_ingestion_ocr_merges_scanned_pages_with_native_text(tmp_path: Path) -> None:
    pdf_bytes = make_pdf(scanned_pages=(2,))
    files = LocalFileStore(tmp_path)
    storage_key, _ = files.put_stream(BytesIO(pdf_bytes), len(pdf_bytes) + 1)
    job = IngestionJob(uuid4(), uuid4(), uuid4(), storage_key, "mixed.pdf", 1, 1)

    extracted = StoredPdfExtractor(files, FakeRecognizer()).extract(job)

    assert [page.page_number for page in extracted.pages] == [1, 2]
    assert extracted.pages[0].provenance == "native"
    assert extracted.pages[0].raw_text.strip() == "Native page"
    assert extracted.pages[1].provenance == "ocr"
    assert extracted.pages[1].raw_text == "Persian scanned page"
    assert extracted.skipped_pages == ()


def test_ingestion_ocr_handles_pdf_with_only_scanned_pages(tmp_path: Path) -> None:
    pdf_bytes = make_pdf(scanned_pages=(1, 2))
    files = LocalFileStore(tmp_path)
    storage_key, _ = files.put_stream(BytesIO(pdf_bytes), len(pdf_bytes) + 1)
    job = IngestionJob(uuid4(), uuid4(), uuid4(), storage_key, "scanned.pdf", 1, 1)

    extracted = StoredPdfExtractor(files, FakeRecognizer()).extract(job)

    assert [page.page_number for page in extracted.pages] == [1, 2]
    assert all(page.provenance == "ocr" for page in extracted.pages)


def make_pdf(*, scanned_pages: tuple[int, ...]) -> bytes:
    document = pymupdf.open()  # type: ignore[no-untyped-call]
    first = document.new_page()
    if 1 in scanned_pages:
        insert_scanned_image(first)
    else:
        first.insert_text((72, 72), "Native page")
    second = document.new_page()
    if 2 in scanned_pages:
        insert_scanned_image(second)
    else:
        second.insert_text((72, 72), "Native page two")
    content = bytes(document.tobytes())  # type: ignore[no-untyped-call]
    document.close()  # type: ignore[no-untyped-call]
    return content


def insert_scanned_image(page: pymupdf.Page) -> None:
    rect = pymupdf.IRect(0, 0, 16, 16)  # type: ignore[no-untyped-call]
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, rect, False)  # type: ignore[no-untyped-call]
    pixmap.clear_with(255)  # type: ignore[no-untyped-call]
    page.insert_image(page.rect, stream=pixmap.tobytes("png"))  # type: ignore[no-untyped-call]
