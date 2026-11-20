import json
import shutil
from pathlib import Path

import pytest

from radbarg.evaluation import DatasetValidationError, validate_dataset

DATASET = Path(__file__).resolve().parents[1] / "data" / "m3"


def test_validate_m3_dataset_reports_slices_and_frozen_split() -> None:
    summary = validate_dataset(DATASET)

    assert summary.corpus_version == "m3-v1"
    assert summary.cases_version == "m3-v1"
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
