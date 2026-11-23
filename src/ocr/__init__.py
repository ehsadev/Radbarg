"""Bounded Persian and English OCR capability for scanned PDF pages."""

from ocr.service import (
    OcrConfig,
    OcrError,
    OcrPageText,
    TesseractAdapter,
    ocr_pdf_pages,
)

__all__ = ["OcrConfig", "OcrError", "OcrPageText", "TesseractAdapter", "ocr_pdf_pages"]
