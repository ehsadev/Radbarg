"""Page-level OCR with bounded PDF rendering and a subprocess edge."""

from __future__ import annotations

import subprocess
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from threading import Event, Thread
from typing import Literal, Protocol

import pymupdf

type OcrErrorKind = Literal[
    "invalid_pdf",
    "encrypted_pdf",
    "pdf_size_limit",
    "page_limit",
    "invalid_page",
    "pixel_limit",
    "output_limit",
    "timeout",
    "engine_failed",
    "invalid_language",
]


class OcrError(ValueError):
    def __init__(self, kind: OcrErrorKind, message: str) -> None:
        super().__init__(message)
        self.kind = kind


@dataclass(frozen=True)
class OcrConfig:
    max_pdf_bytes: int = 50 * 1024 * 1024
    max_pages: int = 100
    dpi: int = 200
    max_pixels_per_page: int = 18_000_000
    max_output_chars: int = 200_000
    timeout_seconds: float = 20.0

    def __post_init__(self) -> None:
        positive = (
            self.max_pdf_bytes,
            self.max_pages,
            self.dpi,
            self.max_pixels_per_page,
            self.max_output_chars,
        )
        if any(value < 1 for value in positive) or self.timeout_seconds <= 0:
            raise ValueError("OCR bounds must be positive")


@dataclass(frozen=True)
class OcrPageText:
    """OCR result retaining the one-based source page and extraction origin."""

    page_number: int
    raw_text: str
    provenance: Literal["ocr"] = "ocr"
    engine: str = "tesseract"
    languages: tuple[str, ...] = ()


class ImageTextRecognizer(Protocol):
    def recognize(self, png: bytes, languages: tuple[str, ...]) -> str: ...


class TesseractAdapter:
    """Run a Tesseract-compatible binary without invoking a shell."""

    def __init__(
        self,
        command: Sequence[str] = ("tesseract",),
        *,
        timeout_seconds: float = 20.0,
        max_output_bytes: int = 1_000_000,
    ) -> None:
        if not command or timeout_seconds <= 0 or max_output_bytes < 1:
            raise ValueError("OCR command, timeout, and output limit must be positive")
        self._command = tuple(command)
        self._timeout_seconds = timeout_seconds
        self._max_output_bytes = max_output_bytes

    def recognize(self, png: bytes, languages: tuple[str, ...]) -> str:
        if not png.startswith(b"\x89PNG\r\n\x1a\n"):
            raise OcrError("engine_failed", "OCR input is not a PNG image")
        if not languages or any(
            language not in {"eng", "fas"} for language in languages
        ):
            raise OcrError(
                "invalid_language", "Only English and Persian OCR are supported"
            )
        with tempfile.TemporaryDirectory(prefix="radbarg-ocr-") as directory:
            image_path = Path(directory) / "page.png"
            image_path.write_bytes(png)
            try:
                process = subprocess.Popen(
                    [
                        *self._command,
                        str(image_path),
                        "stdout",
                        "-l",
                        "+".join(languages),
                    ],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    shell=False,
                )
            except OSError as exc:
                raise OcrError(
                    "engine_failed", "OCR executable could not be started"
                ) from exc

            output = bytearray()
            overflow = Event()

            def read_output() -> None:
                assert process.stdout is not None
                while chunk := process.stdout.read(4096):
                    remaining = self._max_output_bytes + 1 - len(output)
                    if remaining > 0:
                        output.extend(chunk[:remaining])
                    if len(output) > self._max_output_bytes:
                        overflow.set()
                        process.kill()
                        return

            reader = Thread(target=read_output, daemon=True)
            reader.start()
            try:
                process.wait(timeout=self._timeout_seconds)
            except subprocess.TimeoutExpired as exc:
                process.kill()
                process.wait()
                reader.join()
                raise OcrError(
                    "timeout", "OCR executable exceeded its time limit"
                ) from exc
            reader.join()
            if overflow.is_set():
                raise OcrError("output_limit", "OCR output exceeded its byte limit")
            if process.returncode != 0:
                raise OcrError("engine_failed", "OCR executable returned an error")
            try:
                return bytes(output).decode("utf-8").strip()
            except UnicodeDecodeError as exc:
                raise OcrError(
                    "engine_failed", "OCR output was not valid UTF-8"
                ) from exc


def ocr_pdf_pages(
    pdf_bytes: bytes,
    filename: str,
    page_numbers: Sequence[int],
    recognizer: ImageTextRecognizer,
    *,
    languages: Sequence[str] = ("fa", "en"),
    config: OcrConfig = OcrConfig(),
) -> tuple[OcrPageText, ...]:
    """OCR selected one-based physical pages with bounded rendering and output."""
    if len(pdf_bytes) > config.max_pdf_bytes:
        raise OcrError("pdf_size_limit", "PDF exceeds its byte limit")
    normalized_languages = _normalize_languages(languages)
    if len(set(page_numbers)) != len(page_numbers):
        raise OcrError("invalid_page", "Page numbers must be unique")
    try:
        pdf = pymupdf.open(stream=pdf_bytes, filetype="pdf")  # type: ignore[no-untyped-call]
    except (pymupdf.FileDataError, pymupdf.EmptyFileError, RuntimeError) as exc:
        raise OcrError("invalid_pdf", "PDF could not be parsed") from exc

    results: list[OcrPageText] = []
    total_chars = 0
    try:
        if pdf.needs_pass or (pdf.metadata or {}).get("encryption"):
            raise OcrError("encrypted_pdf", "Encrypted PDFs cannot be OCR processed")
        if pdf.page_count > config.max_pages:
            raise OcrError("page_limit", "PDF exceeds its page limit")
        for page_number in page_numbers:
            if not 1 <= page_number <= pdf.page_count:
                raise OcrError("invalid_page", "OCR page number is outside the PDF")
            page = pdf.load_page(page_number - 1)  # type: ignore[no-untyped-call]
            png = _render_page(page, config)
            text = recognizer.recognize(png, normalized_languages)
            total_chars += len(text)
            if total_chars > config.max_output_chars:
                raise OcrError("output_limit", "OCR text exceeds its character limit")
            results.append(
                OcrPageText(
                    page_number=page_number,
                    raw_text=text,
                    languages=normalized_languages,
                )
            )
    finally:
        pdf.close()  # type: ignore[no-untyped-call]
    return tuple(results)


def _render_page(page: pymupdf.Page, config: OcrConfig) -> bytes:
    scale = config.dpi / 72.0
    max_scale = (
        config.max_pixels_per_page / (page.rect.width * page.rect.height)
    ) ** 0.5
    scale = min(scale, max_scale * 0.99)
    pixmap = page.get_pixmap(
        matrix=pymupdf.Matrix(scale, scale),  # type: ignore[no-untyped-call]
        alpha=False,
        colorspace=pymupdf.csGRAY,
    )
    if pixmap.width * pixmap.height > config.max_pixels_per_page:
        raise OcrError("pixel_limit", "Rendered page exceeds its pixel limit")
    return pixmap.tobytes("png")  # type: ignore[no-untyped-call, no-any-return]


def _normalize_languages(languages: Sequence[str]) -> tuple[str, ...]:
    mapping = {
        "fa": "fas",
        "persian": "fas",
        "fas": "fas",
        "en": "eng",
        "english": "eng",
        "eng": "eng",
    }
    normalized: list[str] = []
    for language in languages:
        mapped = mapping.get(language.lower())
        if mapped is None:
            raise OcrError(
                "invalid_language", "Only English and Persian OCR are supported"
            )
        if mapped not in normalized:
            normalized.append(mapped)
    if not normalized:
        raise OcrError("invalid_language", "At least one OCR language is required")
    return tuple(normalized)
