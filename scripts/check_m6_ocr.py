"""Opt-in OCR evidence audit over the redistributable M1 smoke-test PDFs.

Example: ``uv run python scripts/check_m6_ocr.py --tesseract-command tesseract``.
This corpus is clean digital text rasterized locally, not representative camera
or photocopier scans; use the result as a reproducible smoke audit only.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, TypedDict

import pymupdf

from ingestion.chunks import normalize_for_search
from ocr.service import OcrError, TesseractAdapter


@dataclass(frozen=True)
class LabeledExcerpt:
    document_id: str
    page_number: int
    language: str
    excerpt: str


class AuditCase(TypedDict):
    document_id: str
    page_number: int
    expected_excerpt: str
    matched: bool
    char_errors: int
    char_units: int
    word_errors: int
    word_units: int
    recognized_text: str


class Recognizer(Protocol):
    def recognize(self, png: bytes, languages: tuple[str, ...]) -> str: ...


def load_labels(corpus_dir: Path) -> dict[tuple[str, int], tuple[LabeledExcerpt, ...]]:
    manifest = json.loads((corpus_dir / "manifest.json").read_text(encoding="utf-8"))
    paths = {item["document_id"]: item["path"] for item in manifest["documents"]}
    labels: dict[tuple[str, int], list[LabeledExcerpt]] = defaultdict(list)
    for line in (corpus_dir / "cases.jsonl").read_text(encoding="utf-8").splitlines():
        case = json.loads(line)
        for evidence in case["evidence"]:
            excerpt = LabeledExcerpt(
                document_id=evidence["document_id"],
                page_number=evidence["page_number"],
                language=evidence["language"],
                excerpt=evidence["excerpt"],
            )
            if excerpt.document_id not in paths:
                raise ValueError(
                    f"unknown document ID in evidence: {excerpt.document_id}"
                )
            key = (excerpt.document_id, excerpt.page_number)
            if excerpt not in labels[key]:
                labels[key].append(excerpt)
    return {key: tuple(value) for key, value in labels.items()}


def excerpt_matches(expected: str, recognized: str) -> bool:
    expected_normalized = normalize_for_search(expected)
    recognized_normalized = normalize_for_search(recognized)
    return bool(expected_normalized) and expected_normalized in recognized_normalized


def _best_substring_distance(expected: list[str], observed: list[str]) -> int:
    """Edit distance with free OCR prefix/suffix, for one labeled excerpt."""
    previous = [0] * (len(observed) + 1)
    for expected_index, expected_token in enumerate(expected, start=1):
        current = [expected_index] + [0] * len(observed)
        for observed_index, observed_token in enumerate(observed, start=1):
            current[observed_index] = min(
                current[observed_index - 1] + 1,
                previous[observed_index] + 1,
                previous[observed_index - 1] + (expected_token != observed_token),
            )
        previous = current
    return min(previous)


def _metrics(expected: str, recognized: str) -> dict[str, int | float | bool]:
    expected_text = normalize_for_search(expected)
    observed_text = normalize_for_search(recognized)
    expected_words, observed_words = expected_text.split(), observed_text.split()
    char_errors = _best_substring_distance(list(expected_text), list(observed_text))
    word_errors = _best_substring_distance(expected_words, observed_words)
    return {
        "matched": bool(expected_text) and expected_text in observed_text,
        "char_errors": char_errors,
        "char_units": len(expected_text),
        "word_errors": word_errors,
        "word_units": len(expected_words),
    }


def _render_page_png(page: pymupdf.Page, dpi: int, jpeg_quality: int | None) -> bytes:
    scale = dpi / 72.0
    pixmap = page.get_pixmap(
        matrix=pymupdf.Matrix(scale, scale),  # type: ignore[no-untyped-call]
        alpha=False,
        colorspace=pymupdf.csGRAY,
    )
    if jpeg_quality is None:
        return pixmap.tobytes("png")  # type: ignore[no-untyped-call, no-any-return]
    jpeg = pixmap.tobytes(  # type: ignore[no-untyped-call]
        "jpeg", jpg_quality=jpeg_quality
    )
    recompressed = pymupdf.Pixmap(jpeg)  # type: ignore[no-untyped-call]
    return recompressed.tobytes("png")  # type: ignore[no-untyped-call, no-any-return]


def _profile_summary(rows: list[AuditCase]) -> dict[str, int | float]:
    matched = sum(row["matched"] is True for row in rows)
    char_units = sum(row["char_units"] for row in rows)
    word_units = sum(row["word_units"] for row in rows)
    char_errors = sum(row["char_errors"] for row in rows)
    word_errors = sum(row["word_errors"] for row in rows)
    return {
        "matched_excerpts": matched,
        "total_excerpts": len(rows),
        "excerpt_containment_rate": matched / len(rows) if rows else 0.0,
        "character_errors": char_errors,
        "reference_characters": char_units,
        "cer": char_errors / char_units if char_units else 0.0,
        "word_errors": word_errors,
        "reference_words": word_units,
        "wer": word_errors / word_units if word_units else 0.0,
    }


def run_audit(
    corpus_dir: Path,
    recognizer: Recognizer,
    *,
    dpi: int = 200,
    degraded_dpi: int = 110,
    degraded_jpeg_quality: int = 55,
) -> dict[str, object]:
    if dpi < 72 or dpi > 600 or degraded_dpi < 72 or degraded_dpi > dpi:
        raise ValueError(
            "DPI values must satisfy 72 <= degraded DPI <= clean DPI <= 600"
        )
    if not 1 <= degraded_jpeg_quality <= 100:
        raise ValueError("degraded JPEG quality must be between 1 and 100")
    manifest = json.loads((corpus_dir / "manifest.json").read_text(encoding="utf-8"))
    paths = {item["document_id"]: item["path"] for item in manifest["documents"]}
    languages = {
        item["document_id"]: item["language"] for item in manifest["documents"]
    }
    labels = load_labels(corpus_dir)
    profiles = {
        "clean": {"dpi": dpi, "jpeg_recompression_quality": None},
        "degraded": {
            "dpi": degraded_dpi,
            "jpeg_recompression_quality": degraded_jpeg_quality,
        },
    }
    by_profile_language: dict[str, dict[str, list[AuditCase]]] = {
        name: defaultdict(list) for name in profiles
    }

    for (document_id, page_number), excerpts in sorted(labels.items()):
        language = languages[document_id]
        code = {"en": "eng", "fa": "fas"}.get(language)
        if code is None:
            raise ValueError(f"unsupported corpus language: {language}")
        pdf_path = corpus_dir / paths[document_id]
        with pymupdf.open(pdf_path) as pdf:  # type: ignore[no-untyped-call]
            if not 1 <= page_number <= pdf.page_count:
                raise ValueError(f"labeled page {page_number} outside {pdf_path.name}")
            page = pdf.load_page(page_number - 1)
            rendered = {
                "clean": _render_page_png(page, dpi, None),
                "degraded": _render_page_png(page, degraded_dpi, degraded_jpeg_quality),
            }
        for profile, png in rendered.items():
            recognized = recognizer.recognize(png, (code,))
            for excerpt in excerpts:
                metrics = _metrics(excerpt.excerpt, recognized)
                by_profile_language[profile][language].append(
                    AuditCase(
                        document_id=document_id,
                        page_number=page_number,
                        expected_excerpt=excerpt.excerpt,
                        matched=bool(metrics["matched"]),
                        char_errors=int(metrics["char_errors"]),
                        char_units=int(metrics["char_units"]),
                        word_errors=int(metrics["word_errors"]),
                        word_units=int(metrics["word_units"]),
                        recognized_text=recognized,
                    )
                )

    summary: dict[str, dict[str, dict[str, int | float]]] = {
        profile: {
            language: _profile_summary(rows)
            for language, rows in sorted(by_profile_language[profile].items())
        }
        for profile in profiles
    }
    return {
        "corpus": "data/m1, manifest m1-v1, CC0-1.0 synthetic text",
        "input_limitation": "digitally typeset pages rasterized locally; degraded profile uses lower resolution and deterministic JPEG recompression; neither profile represents camera or photocopier scans",
        "comparison": "normalized excerpt CER/WER use minimum edit distance against any OCR substring; containment is exact normalized excerpt substring",
        "profiles": profiles,
        "results": summary,
        "cases": {
            profile: [
                row for rows in by_profile_language[profile].values() for row in rows
            ]
            for profile in profiles
        },
    }


def _engine_metadata(command: tuple[str, ...]) -> dict[str, object]:
    result: dict[str, object] = {"command": list(command)}
    for option, key in (
        ("--version", "version"),
        ("--list-langs", "available_languages"),
    ):
        try:
            process = subprocess.run(
                [*command, option],
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RuntimeError(
                f"could not query OCR engine using {command[0]}"
            ) from exc
        if process.returncode != 0:
            raise RuntimeError(f"OCR engine option {option} failed")
        result[key] = process.stdout.strip().splitlines()
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus-dir", type=Path, default=Path("data/m1"))
    parser.add_argument("--dpi", type=int, default=200)
    parser.add_argument("--degraded-dpi", type=int, default=110)
    parser.add_argument("--degraded-jpeg-quality", type=int, default=55)
    parser.add_argument(
        "--tesseract-command",
        default=os.environ.get("RADBARG_TESSERACT_COMMAND", "tesseract"),
        help="Tesseract command, optionally with arguments (default: env or tesseract)",
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    command = tuple(shlex.split(args.tesseract_command))
    if not command:
        parser.error("Tesseract command must not be empty")
    try:
        metadata = _engine_metadata(command)
        report = run_audit(
            args.corpus_dir,
            TesseractAdapter(command),
            dpi=args.dpi,
            degraded_dpi=args.degraded_dpi,
            degraded_jpeg_quality=args.degraded_jpeg_quality,
        )
    except (OcrError, RuntimeError, OSError, ValueError) as exc:
        print(f"OCR audit failed: {exc}", file=sys.stderr)
        return 2
    report["engine"] = metadata
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print("Wrote OCR audit report.")
    else:
        print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
