import pytest

from evaluation.scoring import PredictionValidationError, score_run


def fixture_cases() -> list[dict[str, object]]:
    return [
        {
            "id": "multi-evidence",
            "split": "development",
            "question_language": "en",
            "category": "multiple_documents",
            "expected_behavior": "answer",
            "evidence": [
                {
                    "document_id": "doc-a",
                    "page_number": 1,
                    "language": "en",
                    "excerpt": "alpha fact",
                },
                {
                    "document_id": "doc-b",
                    "page_number": 2,
                    "language": "en",
                    "excerpt": "beta fact",
                },
            ],
        },
        {
            "id": "no-evidence",
            "split": "development",
            "question_language": "fa",
            "category": "unanswerable",
            "expected_behavior": "abstain",
            "evidence": [],
        },
        {
            "id": "clarification",
            "split": "comparison",
            "question_language": "en",
            "category": "ambiguous",
            "expected_behavior": "clarify",
            "evidence": [],
        },
    ]


def fixture_predictions() -> list[dict[str, object]]:
    return [
        {
            "case_id": "multi-evidence",
            "observed_behavior": "answer",
            "answer": "Alpha and beta.",
            "hits": [
                {
                    "chunk_id": "a1",
                    "document_id": "doc-a",
                    "page_number": 1,
                    "excerpt": "alpha fact and more text",
                },
                {
                    "chunk_id": "a1-duplicate",
                    "document_id": "doc-a",
                    "page_number": 1,
                    "excerpt": "alpha fact and more text",
                },
            ],
            "citations": [{"chunk_id": "a1"}],
            "claims": [
                {"claim_id": "claim-1", "supported": True, "citation_ids": ["a1"]}
            ],
            "citation_judgments": [
                {"claim_id": "claim-1", "chunk_id": "a1", "supported": True}
            ],
            "correctness": True,
            "latency_ms": 100,
            "prompt_tokens": 10,
            "completion_tokens": 2,
            "cost_usd": 0.1,
        },
        {
            "case_id": "no-evidence",
            "observed_behavior": "answer",
            "answer": "It costs five dollars.",
            "hits": [],
            "citations": [],
            "claims": [{"claim_id": "claim-1", "supported": False, "citation_ids": []}],
            "correctness": False,
            "latency_ms": 200,
            "prompt_tokens": 20,
            "completion_tokens": 3,
            "cost_usd": 0.2,
        },
        {
            "case_id": "clarification",
            "observed_behavior": "error",
            "answer": "",
            "hits": [],
            "citations": [],
            "latency_ms": 300,
        },
    ]


def test_score_run_uses_hand_calculated_metrics_and_slices() -> None:
    report = score_run(
        fixture_cases(), fixture_predictions(), top_k=2, dataset_version="test-v1"
    )
    overall = report["metrics"]["overall"]["all"]

    assert report["dataset_version"] == "test-v1"
    assert report["case_count"] == report["prediction_count"] == 3
    assert overall["retrieval"]["evidence_recall_at_2"] == {
        "numerator": 1,
        "denominator": 2,
        "value": 0.5,
    }
    assert overall["retrieval"]["full_evidence_coverage_at_2"]["value"] == 0
    assert overall["unsupported_answer_rate"]["value"] == 1
    assert overall["provider_error_rate"]["value"] == pytest.approx(1 / 3)
    assert overall["behavior_accuracy"]["value"] == pytest.approx(1 / 3)
    assert overall["citation_accuracy"]["value"] == 1
    assert overall["answer_citation_coverage"]["value"] == 0.5
    assert overall["unsupported_claim_rate"]["value"] == 0.5
    assert overall["unsupported_uncited_claims"] == 1
    assert overall["operations"]["latency_ms_p50"] == 200
    assert overall["operations"]["latency_ms_p95"] == 300
    assert overall["operations"]["prompt_tokens_total"] == 30
    assert (
        report["metrics"]["language"]["fa"]["unsupported_answer_rate"]["denominator"]
        == 1
    )


@pytest.mark.parametrize(
    ("predictions", "message"),
    [
        (fixture_predictions()[:-1], "omit 1 dataset cases"),
        (fixture_predictions() + [fixture_predictions()[0]], "duplicate prediction"),
        (
            fixture_predictions()
            + [{"case_id": "unknown", "observed_behavior": "error"}],
            "unknown case",
        ),
    ],
)
def test_score_run_rejects_incomplete_or_mismatched_predictions(
    predictions: list[dict[str, object]], message: str
) -> None:
    with pytest.raises(PredictionValidationError, match=message):
        score_run(fixture_cases(), predictions)


def test_score_run_rejects_citation_not_present_in_retrieved_hits() -> None:
    predictions = fixture_predictions()
    predictions[0]["citations"] = [{"chunk_id": "outside-context"}]
    predictions[0].pop("citation_judgments")

    report = score_run(fixture_cases(), predictions)

    assert report["cases"][0]["invalid_citations"] == 1
    assert report["metrics"]["overall"]["all"]["invalid_citation_rate"]["value"] == 1


def test_score_run_marks_answer_metrics_not_applicable_for_retrieval_only() -> None:
    predictions = [
        {"case_id": case["id"], "observed_behavior": "not_run", "hits": []}
        for case in fixture_cases()
    ]

    metrics = score_run(fixture_cases(), predictions)["metrics"]["overall"]["all"]

    assert metrics["behavior_accuracy"] == {
        "numerator": 0,
        "denominator": 0,
        "value": None,
    }
    assert metrics["provider_error_rate"]["value"] is None
    assert metrics["unsupported_answer_rate"]["value"] is None


def test_score_run_separates_retrieval_failures_from_provider_errors() -> None:
    cases = fixture_cases()[:1]
    predictions = [
        {
            "case_id": "multi-evidence",
            "observed_behavior": "error",
            "error_stage": "retrieval",
            "hits": [],
        }
    ]

    metrics = score_run(cases, predictions)["metrics"]["overall"]["all"]

    assert metrics["provider_error_rate"]["value"] is None
    assert metrics["retrieval_error_rate"]["value"] == 1
    assert metrics["infrastructure_error_rate"]["value"] == 1


def test_score_run_can_filter_a_frozen_split_from_full_predictions() -> None:
    report = score_run(
        fixture_cases(),
        fixture_predictions(),
        split="comparison",
    )

    assert report["selected_split"] == "comparison"
    assert report["case_count"] == 1
    assert report["cases"][0]["case_id"] == "clarification"
