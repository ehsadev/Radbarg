import sys
from pathlib import Path
from typing import cast

import pytest

from ocr.service import (
    OcrConfig,
    OcrError,
    OcrPageText,
    TesseractAdapter,
    ocr_pdf_pages,
)


class RecordingRecognizer:
    def __init__(self, texts: tuple[str, ...] = ("recognized",)) -> None:
        self.texts = texts
        self.calls: list[tuple[bytes, tuple[str, ...]]] = []

    def recognize(self, png: bytes, languages: tuple[str, ...]) -> str:
        self.calls.append((png, languages))
        return self.texts[min(len(self.calls) - 1, len(self.texts) - 1)]


def test_ocr_preserves_one_based_page_and_persian_english_languages() -> None:
    recognizer = RecordingRecognizer(("first", "متن دوم"))
    pages = ocr_pdf_pages(
        make_pdf(3), "scan.pdf", [2, 3], recognizer, languages=("fa", "en")
    )

    assert pages == (
        OcrPageText(2, "first", languages=("fas", "eng")),
        OcrPageText(3, "متن دوم", languages=("fas", "eng")),
    )
    assert len(recognizer.calls) == 2
    assert all(png.startswith(b"\x89PNG\r\n\x1a\n") for png, _ in recognizer.calls)
    assert all(languages == ("fas", "eng") for _, languages in recognizer.calls)


def test_ocr_rejects_pdf_page_language_and_byte_limits() -> None:
    recognizer = RecordingRecognizer()

    with pytest.raises(OcrError) as error:
        ocr_pdf_pages(
            make_pdf(2), "scan.pdf", [1], recognizer, config=OcrConfig(max_pages=1)
        )
    assert error.value.kind == "page_limit"
    with pytest.raises(OcrError) as error:
        ocr_pdf_pages(make_pdf(1), "scan.pdf", [0], recognizer)
    assert error.value.kind == "invalid_page"
    with pytest.raises(OcrError) as error:
        ocr_pdf_pages(make_pdf(1), "scan.pdf", [1], recognizer, languages=("ar",))
    assert error.value.kind == "invalid_language"
    with pytest.raises(OcrError) as error:
        ocr_pdf_pages(
            make_pdf(1), "scan.pdf", [1], recognizer, config=OcrConfig(max_pdf_bytes=4)
        )
    assert error.value.kind == "pdf_size_limit"


def test_ocr_caps_total_text_and_page_pixels() -> None:
    recognizer = RecordingRecognizer(("x" * 10,))
    with pytest.raises(OcrError) as error:
        ocr_pdf_pages(
            make_pdf(1),
            "scan.pdf",
            [1],
            recognizer,
            config=OcrConfig(max_output_chars=5),
        )
    assert error.value.kind == "output_limit"

    large_page = make_pdf(1, width=1200, height=1600)
    scaled_recognizer = RecordingRecognizer()
    results = ocr_pdf_pages(
        large_page,
        "large-scan.pdf",
        [1],
        scaled_recognizer,
        config=OcrConfig(dpi=300, max_pixels_per_page=100_000),
    )
    assert results[0].page_number == 1
    assert len(scaled_recognizer.calls) == 1


def test_tesseract_adapter_uses_safe_arguments_and_bounds_output(
    tmp_path: Path,
) -> None:
    script = tmp_path / "fake_tesseract.py"
    script.write_text(
        "import sys\nassert sys.argv[-1] == 'fas+eng'\nprint('fake OCR result')\n",
        encoding="utf-8",
    )
    adapter = TesseractAdapter((sys.executable, str(script)), max_output_bytes=100)

    assert adapter.recognize(png_bytes(), ("fas", "eng")) == "fake OCR result"

    noisy = tmp_path / "noisy.py"
    noisy.write_text("print('x' * 10000)\n", encoding="utf-8")
    with pytest.raises(OcrError) as error:
        TesseractAdapter(
            (sys.executable, str(noisy)), timeout_seconds=3, max_output_bytes=64
        ).recognize(png_bytes(), ("eng",))
    assert error.value.kind == "output_limit"


def test_tesseract_adapter_times_out_and_does_not_use_shell(tmp_path: Path) -> None:
    slow = tmp_path / "slow.py"
    slow.write_text("import time\ntime.sleep(3)\n", encoding="utf-8")
    with pytest.raises(OcrError) as error:
        TesseractAdapter((sys.executable, str(slow)), timeout_seconds=0.1).recognize(
            png_bytes(), ("eng",)
        )
    assert error.value.kind == "timeout"


def make_pdf(page_count: int, *, width: float = 612, height: float = 792) -> bytes:
    import pymupdf

    pdf = pymupdf.open()  # type: ignore[no-untyped-call]
    for _ in range(page_count):
        pdf.new_page(width=width, height=height)
    data = pdf.tobytes()  # type: ignore[no-untyped-call]
    pdf.close()  # type: ignore[no-untyped-call]
    return cast(bytes, data)


def png_bytes() -> bytes:
    import pymupdf

    pixmap = pymupdf.Pixmap(  # type: ignore[no-untyped-call]
        pymupdf.csRGB,
        pymupdf.IRect(0, 0, 1, 1),  # type: ignore[no-untyped-call]
        False,
    )
    pixmap.clear_with(255)  # type: ignore[no-untyped-call]
    return cast(bytes, pixmap.tobytes("png"))  # type: ignore[no-untyped-call]
