"""Deterministic, provider-independent metrics for versioned evaluation runs."""

import math
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

from ingestion.chunks import normalize_for_search

OBSERVED_BEHAVIORS = {"answer", "abstain", "clarify", "error", "not_run"}


class PredictionValidationError(ValueError):
    """A raw evaluation prediction is missing or misstates required fields."""


def score_run(
    cases: Sequence[Mapping[str, Any]],
    predictions: Sequence[Mapping[str, Any]],
    *,
    top_k: int = 5,
    dataset_version: str | None = None,
    split: str | None = None,
) -> dict[str, Any]:
    """Score a complete run, retaining per-case results and explicit denominators."""
    if top_k < 1:
        raise ValueError("top_k must be positive")
    if split not in {None, "development", "comparison"}:
        raise ValueError("split must be development, comparison or None")
    all_case_ids = {_required_text(case, "id", "case") for case in cases}
    selected_cases = [
        case for case in cases if split is None or case.get("split") == split
    ]
    case_by_id: dict[str, Mapping[str, Any]] = {}
    for case in selected_cases:
        case_id = _required_text(case, "id", "case")
        if case_id in case_by_id:
            raise PredictionValidationError(f"duplicate case id in dataset: {case_id}")
        case_by_id[case_id] = case
    prediction_by_id: dict[str, Mapping[str, Any]] = {}
    for prediction in predictions:
        case_id = _required_text(prediction, "case_id", "prediction")
        if case_id in prediction_by_id:
            raise PredictionValidationError(f"duplicate prediction for case: {case_id}")
        if case_id not in all_case_ids:
            raise PredictionValidationError(
                f"prediction references unknown case: {case_id}"
            )
        if case_id not in case_by_id:
            continue
        prediction_by_id[case_id] = prediction
    missing = sorted(case_by_id.keys() - prediction_by_id.keys())
    if missing:
        raise PredictionValidationError(
            f"predictions omit {len(missing)} dataset cases; first missing: {missing[0]}"
        )

    scored: list[dict[str, Any]] = []
    for case_id, case in case_by_id.items():
        scored.append(_score_case(case, prediction_by_id[case_id], top_k=top_k))

    slices: dict[str, dict[str, list[dict[str, Any]]]] = {
        "overall": {"all": scored},
        "language": defaultdict(list),
        "category": defaultdict(list),
        "evidence_language": defaultdict(list),
        "split": defaultdict(list),
    }
    for result in scored:
        case = case_by_id[result["case_id"]]
        slices["language"][case["question_language"]].append(result)
        slices["category"][case["category"]].append(result)
        evidence_languages = {item["language"] for item in case.get("evidence", [])}
        evidence_slice = (
            next(iter(evidence_languages))
            if len(evidence_languages) == 1
            else "mixed"
            if evidence_languages
            else "none"
        )
        slices["evidence_language"][evidence_slice].append(result)
        slices["split"][case["split"]].append(result)

    summary = {
        name: {
            key: _aggregate(group, top_k=top_k) for key, group in sorted(groups.items())
        }
        for name, groups in slices.items()
    }
    return {
        "dataset_version": dataset_version,
        "selected_split": split or "all",
        "case_count": len(case_by_id),
        "prediction_count": len(prediction_by_id),
        "top_k": top_k,
        "metrics": summary,
        "cases": scored,
    }


def _score_case(
    case: Mapping[str, Any], prediction: Mapping[str, Any], *, top_k: int
) -> dict[str, Any]:
    case_id = _required_text(case, "id", "case")
    behavior = _required_text(prediction, "observed_behavior", f"prediction {case_id}")
    if behavior not in OBSERVED_BEHAVIORS:
        raise PredictionValidationError(
            f"prediction {case_id}.observed_behavior must be one of "
            f"{', '.join(sorted(OBSERVED_BEHAVIORS))}"
        )
    error_stage = prediction.get("error_stage")
    if behavior == "error":
        error_stage = error_stage or "provider"
        if error_stage not in {"retrieval", "provider", "evaluation"}:
            raise PredictionValidationError(
                f"prediction {case_id}.error_stage is invalid"
            )
    elif error_stage is not None:
        raise PredictionValidationError(
            f"prediction {case_id}.error_stage requires error behavior"
        )
    hits = _array_of_objects(prediction.get("hits", []), f"prediction {case_id}.hits")
    citations = _array_of_objects(
        prediction.get("citations", []), f"prediction {case_id}.citations"
    )
    hit_ids: set[str] = set()
    for index, hit in enumerate(hits):
        hit_ids.add(
            _required_text(hit, "chunk_id", f"prediction {case_id}.hits[{index}]")
        )
    invalid_citations = 0
    citation_ids: set[str] = set()
    for index, citation in enumerate(citations):
        chunk_id = _required_text(
            citation, "chunk_id", f"prediction {case_id}.citations[{index}]"
        )
        citation_ids.add(chunk_id)
        if chunk_id not in hit_ids:
            invalid_citations += 1

    evidence = case.get("evidence", [])
    if not isinstance(evidence, list):
        raise PredictionValidationError(f"case {case_id}.evidence must be an array")
    required = {
        (
            _required_text(item, "document_id", f"case {case_id}.evidence"),
            _positive_int(item, "page_number", f"case {case_id}.evidence"),
            normalize_for_search(
                _required_text(item, "excerpt", f"case {case_id}.evidence")
            ),
        )
        for item in evidence
    }
    retrieved: set[tuple[str, int, str]] = set()
    for hit in hits[:top_k]:
        document_id = _required_text(hit, "document_id", f"prediction {case_id}.hits")
        page_number = _positive_int(hit, "page_number", f"prediction {case_id}.hits")
        excerpt = normalize_for_search(
            _required_text(hit, "excerpt", f"prediction {case_id}.hits")
        )
        for document_id_expected, page_expected, excerpt_expected in required:
            if (
                document_id == document_id_expected
                and page_number == page_expected
                and _contains_evidence(excerpt, excerpt_expected)
            ):
                retrieved.add((document_id_expected, page_expected, excerpt_expected))

    recall = len(retrieved) / len(required) if required else None
    coverage = bool(required) and len(retrieved) == len(required)
    expected = case["expected_behavior"]
    output_answer = prediction.get("answer", "")
    if not isinstance(output_answer, str):
        raise PredictionValidationError(f"prediction {case_id}.answer must be text")
    if behavior == "answer" and not output_answer.strip():
        raise PredictionValidationError(
            f"prediction {case_id}: answer behavior requires non-empty answer text"
        )
    if behavior != "answer" and citations:
        raise PredictionValidationError(
            f"prediction {case_id}: only answer behavior may include citations"
        )

    claims = _array_of_objects(
        prediction.get("claims", []), f"prediction {case_id}.claims"
    )
    unsupported_claims = 0
    unsupported_uncited_claims = 0
    for index, claim in enumerate(claims):
        label = f"prediction {case_id}.claims[{index}]"
        supported = claim.get("supported")
        claim_citations = claim.get("citation_ids", [])
        if not isinstance(supported, bool):
            raise PredictionValidationError(f"{label}.supported must be boolean")
        if not isinstance(claim_citations, list) or any(
            not isinstance(item, str) for item in claim_citations
        ):
            raise PredictionValidationError(f"{label}.citation_ids must be strings")
        if not supported:
            unsupported_claims += 1
            if not claim_citations:
                unsupported_uncited_claims += 1
    citation_judgments = _array_of_objects(
        prediction.get("citation_judgments", []),
        f"prediction {case_id}.citation_judgments",
    )
    supported_citation_pairs = 0
    for index, judgment in enumerate(citation_judgments):
        label = f"prediction {case_id}.citation_judgments[{index}]"
        chunk_id = _required_text(judgment, "chunk_id", label)
        supported = judgment.get("supported")
        if not isinstance(supported, bool):
            raise PredictionValidationError(f"{label}.supported must be boolean")
        if chunk_id not in citation_ids:
            raise PredictionValidationError(
                f"{label}.chunk_id does not match a returned citation"
            )
        supported_citation_pairs += int(supported)

    correctness = prediction.get("correctness")
    if correctness is not None and not isinstance(correctness, bool):
        raise PredictionValidationError(
            f"prediction {case_id}.correctness must be boolean or null"
        )
    latency = _optional_nonnegative_number(prediction, "latency_ms", case_id)
    prompt_tokens = _optional_nonnegative_int(prediction, "prompt_tokens", case_id)
    completion_tokens = _optional_nonnegative_int(
        prediction, "completion_tokens", case_id
    )
    cost_usd = _optional_nonnegative_number(prediction, "cost_usd", case_id)
    return {
        "case_id": case_id,
        "expected_behavior": expected,
        "observed_behavior": behavior,
        "error_stage": error_stage,
        "behavior_correct": None if behavior == "not_run" else behavior == expected,
        "evidence_recall_at_k": recall,
        "evidence_covered_at_k": coverage if required else None,
        "required_evidence_units": len(required),
        "retrieved_evidence_units": len(retrieved),
        "returned_citations": len(citations),
        "invalid_citations": invalid_citations,
        "unsupported_claims": unsupported_claims,
        "claims_count": len(claims),
        "unsupported_uncited_claims": unsupported_uncited_claims,
        "citation_judgments": len(citation_judgments),
        "supported_citation_pairs": supported_citation_pairs,
        "correctness": correctness,
        "latency_ms": latency,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "cost_usd": cost_usd,
    }


def _aggregate(results: Sequence[Mapping[str, Any]], *, top_k: int) -> dict[str, Any]:
    answerable = [row for row in results if row["required_evidence_units"] > 0]
    abstain_expected = [row for row in results if row["expected_behavior"] == "abstain"]
    usable_abstain = [
        row
        for row in abstain_expected
        if row["observed_behavior"] not in {"error", "not_run"}
    ]
    behavior_results = [row for row in results if row["behavior_correct"] is not None]
    provider_attempted = [
        row
        for row in results
        if row["observed_behavior"] != "not_run" and row["error_stage"] != "retrieval"
    ]
    judged = [row for row in results if row["correctness"] is not None]
    citation_judged = sum(row["citation_judgments"] for row in results)
    citation_supported = sum(row["supported_citation_pairs"] for row in results)
    citation_count = sum(row["returned_citations"] for row in results)
    invalid_citations = sum(row["invalid_citations"] for row in results)
    latencies = [row["latency_ms"] for row in results if row["latency_ms"] is not None]
    return {
        "case_count": len(results),
        "outcomes": dict(
            sorted(Counter(row["observed_behavior"] for row in results).items())
        ),
        "retrieval": {
            f"evidence_recall_at_{top_k}": _ratio(
                sum(row["retrieved_evidence_units"] for row in answerable),
                sum(row["required_evidence_units"] for row in answerable),
            ),
            f"full_evidence_coverage_at_{top_k}": _ratio(
                sum(row["evidence_covered_at_k"] is True for row in answerable),
                len(answerable),
            ),
        },
        "behavior_accuracy": _ratio(
            sum(row["behavior_correct"] is True for row in behavior_results),
            len(behavior_results),
        ),
        "unsupported_answer_rate": _ratio(
            sum(row["observed_behavior"] == "answer" for row in usable_abstain),
            len(usable_abstain),
        ),
        "provider_error_rate": _ratio(
            sum(
                row["observed_behavior"] == "error" and row["error_stage"] == "provider"
                for row in provider_attempted
            ),
            len(provider_attempted),
        ),
        "retrieval_error_rate": _ratio(
            sum(
                row["observed_behavior"] == "error"
                and row["error_stage"] == "retrieval"
                for row in results
            ),
            len(results),
        ),
        "infrastructure_error_rate": _ratio(
            sum(row["observed_behavior"] == "error" for row in results), len(results)
        ),
        "answer_correctness": _ratio(
            sum(row["correctness"] is True for row in judged), len(judged)
        ),
        "citation_accuracy": _ratio(citation_supported, citation_judged),
        "answer_citation_coverage": _ratio(
            sum(
                row["observed_behavior"] == "answer" and row["returned_citations"] > 0
                for row in results
            ),
            sum(row["observed_behavior"] == "answer" for row in results),
        ),
        "invalid_citation_rate": _ratio(invalid_citations, citation_count),
        "unsupported_claim_rate": _ratio(
            sum(row["unsupported_claims"] for row in results),
            sum(row["claims_count"] for row in results),
        ),
        "unsupported_uncited_claims": sum(
            row["unsupported_uncited_claims"] for row in results
        ),
        "operations": {
            "latency_ms_p50": _nearest_rank(latencies, 0.50),
            "latency_ms_p95": _nearest_rank(latencies, 0.95),
            "latency_samples": len(latencies),
            "prompt_tokens_total": _sum_if_present(results, "prompt_tokens"),
            "completion_tokens_total": _sum_if_present(results, "completion_tokens"),
            "cost_usd_total": _sum_if_present(results, "cost_usd"),
        },
    }


def _contains_evidence(hit_excerpt: str, evidence_excerpt: str) -> bool:
    return bool(evidence_excerpt) and evidence_excerpt in hit_excerpt


def _ratio(numerator: int | float, denominator: int | float) -> dict[str, Any]:
    return {
        "numerator": numerator,
        "denominator": denominator,
        "value": numerator / denominator if denominator else None,
    }


def _nearest_rank(values: Sequence[float], percentile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, math.ceil(percentile * len(ordered)) - 1)
    return ordered[index]


def _sum_if_present(rows: Sequence[Mapping[str, Any]], key: str) -> int | float | None:
    values = [row[key] for row in rows if row[key] is not None]
    return sum(values) if values else None


def _required_text(value: Mapping[str, Any], field: str, label: str) -> str:
    item = value.get(field)
    if not isinstance(item, str) or not item.strip():
        raise PredictionValidationError(f"{label}.{field} must be non-empty text")
    return item


def _positive_int(value: Mapping[str, Any], field: str, label: str) -> int:
    item = value.get(field)
    if not isinstance(item, int) or isinstance(item, bool) or item < 1:
        raise PredictionValidationError(f"{label}.{field} must be a positive integer")
    return item


def _array_of_objects(value: Any, label: str) -> list[Mapping[str, Any]]:
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise PredictionValidationError(f"{label} must be an array of objects")
    return value


def _optional_nonnegative_number(
    value: Mapping[str, Any], field: str, case_id: str
) -> float | None:
    item = value.get(field)
    if item is None:
        return None
    if (
        isinstance(item, bool)
        or not isinstance(item, int | float)
        or not math.isfinite(item)
        or item < 0
    ):
        raise PredictionValidationError(
            f"prediction {case_id}.{field} must be a non-negative finite number"
        )
    return float(item)


def _optional_nonnegative_int(
    value: Mapping[str, Any], field: str, case_id: str
) -> int | None:
    item = value.get(field)
    if item is None:
        return None
    if not isinstance(item, int) or isinstance(item, bool) or item < 0:
        raise PredictionValidationError(
            f"prediction {case_id}.{field} must be a non-negative integer"
        )
    return item
