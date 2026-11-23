import json
from pathlib import Path
from typing import cast

import pytest

from scripts import check_m6_ocr
from scripts.check_m6_ocr import excerpt_matches, load_labels, run_audit


def test_m1_labels_are_physical_page_labeled_and_cc0() -> None:
    corpus = Path("data/m1")
    labels = load_labels(corpus)
    manifest = (corpus / "manifest.json").read_text(encoding="utf-8")

    assert '"license": "CC0-1.0"' in manifest
    assert (
        "2be15019e0610e525fa9a0bf54c1102a4ae2c341edce54bf47b65be47589ffe7",
        1,
    ) in labels
    assert (
        "2be15019e0610e525fa9a0bf54c1102a4ae2c341edce54bf47b65be47589ffe7",
        3,
    ) in labels


def test_excerpt_comparison_uses_radbarg_search_normalization() -> None:
    assert excerpt_matches("بازدید پنج‌شنبه‌ها", "OCR: بازدید پنج شنبه ها")
    assert not excerpt_matches("borrow six books", "borrow five books")


def test_audit_groups_matches_by_source_language() -> None:
    class MatchingRecognizer:
        def __init__(self) -> None:
            self.calls = 0

        def recognize(self, png: bytes, languages: tuple[str, ...]) -> str:
            assert png.startswith(b"\x89PNG\r\n\x1a\n")
            assert languages in {("eng",), ("fas",)}
            self.calls += 1
            recognized = {
                "eng": (
                    "A library member can borrow up to six books at once. "
                    "Standard loans are due after fourteen days. "
                    "The book return box is beside the north entrance."
                ),
                "fas": (
                    "بازدید عمومی رصدخانهٔ سرو پنج‌شنبه‌ها ساعت ۱۹ آغاز می‌شود. "
                    "رزرو گروه‌های دانش‌آموزی از طریق سامانهٔ Saba انجام می‌شود. "
                    "دوربین خورشیدی رصدخانه در گنبد شرقی قرار دارد."
                ),
            }[languages[0]]
            if self.calls % 2 == 0:
                recognized = recognized.replace("six", "five").replace("۱۹", "۱۸")
            return recognized

    report = run_audit(Path("data/m1"), MatchingRecognizer())
    assert report["profiles"] == {
        "clean": {"dpi": 200, "jpeg_recompression_quality": None},
        "degraded": {"dpi": 110, "jpeg_recompression_quality": 55},
    }
    results = cast(dict[str, dict[str, dict[str, int | float]]], report["results"])
    assert results["clean"]["en"]["matched_excerpts"] == 3
    assert results["clean"]["fa"]["matched_excerpts"] == 3
    assert results["clean"]["en"]["cer"] == 0.0
    assert results["degraded"]["en"]["matched_excerpts"] == 2
    assert results["degraded"]["en"]["cer"] > 0
    assert results["degraded"]["en"]["wer"] > 0
    cases = cast(dict[str, list[dict[str, object]]], report["cases"])
    assert len(cases["clean"]) == 6
    assert len(cases["degraded"]) == 6


def test_output_file_mode_writes_unicode_report_and_only_prints_confirmation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(check_m6_ocr, "_engine_metadata", lambda command: {})
    monkeypatch.setattr(
        check_m6_ocr,
        "run_audit",
        lambda *args, **kwargs: {"answer": "متن فارسی"},
    )
    target = tmp_path / "audit.json"

    assert check_m6_ocr.main(["--output", str(target)]) == 0

    assert capsys.readouterr().out == "Wrote OCR audit report.\n"
    assert json.loads(target.read_text(encoding="utf-8")) == {
        "answer": "متن فارسی",
        "engine": {},
    }


def test_stdout_mode_emits_ascii_json(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(check_m6_ocr, "_engine_metadata", lambda command: {})
    monkeypatch.setattr(
        check_m6_ocr,
        "run_audit",
        lambda *args, **kwargs: {"answer": "متن فارسی"},
    )

    assert check_m6_ocr.main([]) == 0
    output = capsys.readouterr().out
    assert output.isascii()
    assert json.loads(output) == {"answer": "متن فارسی", "engine": {}}
