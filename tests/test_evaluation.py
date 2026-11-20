import json
import shutil
from pathlib import Path

import pytest

from radbarg.cli import main
from radbarg.evaluation import DatasetValidationError, validate_dataset

DATASET = Path(__file__).resolve().parents[1] / "data" / "m3"


def test_validate_m3_dataset_reports_slices_and_frozen_split() -> None:
    summary = validate_dataset(DATASET)

    assert summary.corpus_version == "m3-v3"
    assert summary.cases_version == "m3-v3"
    assert summary.documents == 2
    assert summary.cases == 101
    assert summary.evidence_units == 50
    assert summary.by_split == {"comparison": 52, "development": 49}
    assert summary.by_language == {"en": 53, "fa": 48}
    assert summary.by_category == {
        "ambiguous": 10,
        "cross_language": 26,
        "direct_lookup": 50,
        "multiple_documents": 5,
        "unanswerable": 10,
    }
    assert summary.by_behavior == {"abstain": 10, "answer": 81, "clarify": 10}


def test_validate_dataset_rejects_evidence_excerpt_not_on_labeled_page(
    tmp_path: Path,
) -> None:
    copy = tmp_path / "dataset"
    shutil.copytree(DATASET, copy)
    cases_path = copy / "cases.jsonl"
    cases = [json.loads(line) for line in cases_path.read_text("utf-8").splitlines()]
    cases[0]["evidence"][0]["excerpt"] = "not on this PDF page"
    cases_path.write_text(
        "".join(json.dumps(case, ensure_ascii=False) + "\n" for case in cases),
        encoding="utf-8",
    )

    with pytest.raises(DatasetValidationError, match="excerpt not found on page"):
        validate_dataset(copy)


def test_validate_dataset_rejects_hash_mismatch(tmp_path: Path) -> None:
    copy = tmp_path / "dataset"
    shutil.copytree(DATASET, copy)
    path = copy / "community-en.pdf"
    path.write_bytes(path.read_bytes() + b"changed")

    with pytest.raises(DatasetValidationError, match="SHA-256/document_id mismatch"):
        validate_dataset(copy)


def test_validate_dataset_rejects_same_language_cross_language_label(
    tmp_path: Path,
) -> None:
    copy = tmp_path / "dataset"
    shutil.copytree(DATASET, copy)
    cases_path = copy / "cases.jsonl"
    cases = [json.loads(line) for line in cases_path.read_text("utf-8").splitlines()]
    case = next(case for case in cases if case["id"] == "en-fa-cross-13")
    case["question_language"] = "fa"
    cases_path.write_text(
        "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in cases),
        encoding="utf-8",
    )

    with pytest.raises(DatasetValidationError, match="opposite-language evidence"):
        validate_dataset(copy)


def test_evaluate_score_cli_writes_report_for_complete_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cases = [
        json.loads(line)
        for line in (DATASET / "cases.jsonl").read_text("utf-8").splitlines()
    ]
    predictions = [
        {
            "case_id": case["id"],
            "observed_behavior": case["expected_behavior"],
            "answer": "synthetic answer"
            if case["expected_behavior"] == "answer"
            else "",
            "hits": [],
            "citations": [],
        }
        for case in cases
    ]
    prediction_file = tmp_path / "predictions.jsonl"
    prediction_file.write_text(
        "".join(json.dumps(item) + "\n" for item in predictions), encoding="utf-8"
    )
    report_file = tmp_path / "report.json"

    assert (
        main(
            [
                "evaluate",
                "score",
                str(DATASET),
                str(prediction_file),
                "--output",
                str(report_file),
            ]
        )
        == 0
    )

    report = json.loads(report_file.read_text("utf-8"))
    assert report["case_count"] == 101
    assert report["dataset_version"] == "m3-v3"
    assert "wrote evaluation report" in capsys.readouterr().out
