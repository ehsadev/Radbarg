from collections.abc import Sequence
from pathlib import Path

from evaluation.benchmark import run_retrieval_cases

DATASET = Path(__file__).resolve().parents[1] / "data" / "m3"


class FixtureEmbedder:
    def count_passage_tokens(self, text: str) -> int:
        return len(text.split()) + 4

    def embed_query(self, text: str) -> Sequence[float]:
        return (1.0, 0.0)

    def embed_passages(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        return [(1.0, 0.0) for _ in texts]


def test_retrieval_runner_records_all_cases_and_run_configuration() -> None:
    configuration, predictions = run_retrieval_cases(
        DATASET,
        FixtureEmbedder(),
        split="development",
        top_k=3,
        code_revision="test-revision",
    )

    assert len(predictions) == 49
    assert all(row["observed_behavior"] == "not_run" for row in predictions)
    assert all(len(row["hits"]) == 3 for row in predictions)
    assert configuration["code_revision"] == "test-revision"
    assert configuration["dataset"]["cases_version"] == "m3-v3"
    assert configuration["dataset"]["selected_cases"] == 49
    assert configuration["retrieval"]["top_k"] == 3
    assert configuration["generation"]["status"] == "not_run"
