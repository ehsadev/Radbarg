"""Load and validate versioned retrieval and answer evaluation datasets."""

import hashlib
import json
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ingestion.chunks import normalize_for_search
from ingestion.pdf import extract_pdf

LANGUAGES = {"fa", "en", "mixed"}
BEHAVIORS = {"answer", "abstain", "clarify"}
CATEGORIES = {
    "direct_lookup",
    "cross_language",
    "multiple_documents",
    "unanswerable",
    "ambiguous",
}
SPLITS = {"development", "comparison"}


class DatasetValidationError(ValueError):
    """The evaluation dataset violates its schema or source evidence contract."""


@dataclass(frozen=True)
class DatasetSummary:
    corpus_version: str
    cases_version: str
    documents: int
    cases: int
    evidence_units: int
    by_split: Mapping[str, int]
    by_language: Mapping[str, int]
    by_category: Mapping[str, int]
    by_behavior: Mapping[str, int]


def validate_dataset(directory: Path, *, minimum_cases: int = 50) -> DatasetSummary:
    """Validate manifest hashes, JSONL cases, and evidence against PDF pages."""
    directory = directory.resolve()
    try:
        manifest = json.loads((directory / "manifest.json").read_text("utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DatasetValidationError(f"cannot read manifest.json: {exc}") from exc
    if not isinstance(manifest, dict):
        raise DatasetValidationError("manifest must be a JSON object")
    corpus_version = _nonempty_string(manifest, "corpus_version", "manifest")
    cases_version = _nonempty_string(manifest, "cases_version", "manifest")
    raw_documents = manifest.get("documents")
    if not isinstance(raw_documents, list) or not raw_documents:
        raise DatasetValidationError("manifest.documents must be a non-empty array")

    documents: dict[str, tuple[dict[int, str], str]] = {}
    for index, raw_document in enumerate(raw_documents):
        label = f"manifest.documents[{index}]"
        if not isinstance(raw_document, dict):
            raise DatasetValidationError(f"{label} must be an object")
        document_id = _nonempty_string(raw_document, "document_id", label)
        relative_path = _nonempty_string(raw_document, "path", label)
        language = _nonempty_string(raw_document, "language", label)
        _nonempty_string(raw_document, "source", label)
        _nonempty_string(raw_document, "license", label)
        digest = _nonempty_string(raw_document, "sha256", label)
        if language not in {"fa", "en"}:
            raise DatasetValidationError(f"{label}.language must be fa or en")
        if document_id in documents:
            raise DatasetValidationError(f"duplicate document_id: {document_id}")
        path = (directory / relative_path).resolve()
        if not path.is_relative_to(directory):
            raise DatasetValidationError(f"{label}.path escapes dataset directory")
        try:
            actual_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError as exc:
            raise DatasetValidationError(f"cannot read {relative_path}: {exc}") from exc
        if digest != actual_hash or document_id != actual_hash:
            raise DatasetValidationError(
                f"{relative_path}: SHA-256/document_id mismatch"
            )
        extracted = extract_pdf(path)
        pages = {
            page.page_number: normalize_for_search(page.raw_text)
            for page in extracted.pages
        }
        if extracted.document_id != document_id:
            raise DatasetValidationError(f"{relative_path}: extracted ID mismatch")
        documents[document_id] = (pages, language)

    cases_path = directory / "cases.jsonl"
    try:
        lines = cases_path.read_text("utf-8").splitlines()
    except OSError as exc:
        raise DatasetValidationError(f"cannot read cases.jsonl: {exc}") from exc
    cases: list[dict[str, Any]] = []
    case_ids: set[str] = set()
    evidence_splits: dict[tuple[str, int, str], str] = {}
    for line_number, line in enumerate(lines, start=1):
        if not line.strip():
            raise DatasetValidationError(f"cases.jsonl:{line_number}: blank line")
        try:
            case = json.loads(line)
        except json.JSONDecodeError as exc:
            raise DatasetValidationError(
                f"cases.jsonl:{line_number}: invalid JSON ({exc.msg})"
            ) from exc
        if not isinstance(case, dict):
            raise DatasetValidationError(
                f"cases.jsonl:{line_number}: case must be object"
            )
        label = f"cases.jsonl:{line_number}"
        case_id = _nonempty_string(case, "id", label)
        if case_id in case_ids:
            raise DatasetValidationError(f"{label}: duplicate case id {case_id}")
        case_ids.add(case_id)
        _nonempty_string(case, "question", label)
        question_language = _nonempty_string(case, "question_language", label)
        split = _nonempty_string(case, "split", label)
        behavior = _nonempty_string(case, "expected_behavior", label)
        category = _nonempty_string(case, "category", label)
        _nonempty_string(case, "reference_answer", label)
        if question_language not in LANGUAGES:
            raise DatasetValidationError(f"{label}.question_language is invalid")
        if split not in SPLITS:
            raise DatasetValidationError(f"{label}.split is invalid")
        if behavior not in BEHAVIORS:
            raise DatasetValidationError(f"{label}.expected_behavior is invalid")
        if category not in CATEGORIES:
            raise DatasetValidationError(f"{label}.category is invalid")
        raw_evidence = case.get("evidence")
        if not isinstance(raw_evidence, list):
            raise DatasetValidationError(f"{label}.evidence must be an array")
        if behavior == "answer" and not raw_evidence:
            raise DatasetValidationError(f"{label}: answer case needs evidence")
        if behavior != "answer" and raw_evidence:
            raise DatasetValidationError(
                f"{label}: non-answer case cannot require evidence"
            )
        for evidence_index, item in enumerate(raw_evidence):
            evidence_label = f"{label}.evidence[{evidence_index}]"
            if not isinstance(item, dict):
                raise DatasetValidationError(f"{evidence_label} must be an object")
            evidence_id = _nonempty_string(item, "document_id", evidence_label)
            excerpt = _nonempty_string(item, "excerpt", evidence_label)
            evidence_language = _nonempty_string(item, "language", evidence_label)
            page_number = item.get("page_number")
            if (
                not isinstance(page_number, int)
                or isinstance(page_number, bool)
                or page_number < 1
            ):
                raise DatasetValidationError(
                    f"{evidence_label}.page_number must be positive"
                )
            if evidence_language not in {"fa", "en"}:
                raise DatasetValidationError(
                    f"{evidence_label}.language must be fa or en"
                )
            if evidence_id not in documents:
                raise DatasetValidationError(f"{evidence_label}: unknown document_id")
            pages, document_language = documents[evidence_id]
            if evidence_language != document_language:
                raise DatasetValidationError(
                    f"{evidence_label}: evidence language mismatch"
                )
            page_text = pages.get(page_number)
            if page_text is None:
                raise DatasetValidationError(
                    f"{evidence_label}: physical page not found"
                )
            normalized_excerpt = normalize_for_search(excerpt)
            if not normalized_excerpt or normalized_excerpt not in page_text:
                raise DatasetValidationError(
                    f"{evidence_label}: excerpt not found on page"
                )
            key = (evidence_id, page_number, normalized_excerpt)
            previous_split = evidence_splits.setdefault(key, split)
            if previous_split != split:
                raise DatasetValidationError(
                    f"{label}: evidence unit appears in both dataset splits"
                )
        if category == "cross_language" and any(
            item.get("language") == question_language for item in raw_evidence
        ):
            raise DatasetValidationError(
                f"{label}: cross-language case requires opposite-language evidence"
            )
        cases.append(case)

    if len(cases) < minimum_cases:
        raise DatasetValidationError(
            f"dataset has {len(cases)} cases; requires at least {minimum_cases}"
        )
    return DatasetSummary(
        corpus_version,
        cases_version,
        len(documents),
        len(cases),
        len(evidence_splits),
        dict(sorted(Counter(case["split"] for case in cases).items())),
        dict(sorted(Counter(case["question_language"] for case in cases).items())),
        dict(sorted(Counter(case["category"] for case in cases).items())),
        dict(sorted(Counter(case["expected_behavior"] for case in cases).items())),
    )


def _nonempty_string(value: Mapping[str, Any], field: str, label: str) -> str:
    item = value.get(field)
    if not isinstance(item, str) or not item.strip():
        raise DatasetValidationError(f"{label}.{field} must be non-empty text")
    return item
