"""Run reproducible retrieval-only evaluation passes over frozen cases."""

import hashlib
import json
import platform
import sys
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any

from evaluation.datasets import validate_dataset
from ingestion.embeddings import MODEL_ID, MODEL_REVISION, EmbeddingError
from ingestion.pdf import PdfError, extract_pdf
from retrieval.service import Embedder, search_documents


def run_retrieval_cases(
    dataset_dir: Path,
    embedder: Embedder,
    *,
    split: str = "comparison",
    top_k: int = 5,
    chunk_token_budget: int = 256,
    chunk_overlap_words: int = 24,
    code_revision: str = "unknown",
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Run local retrieval and return its configuration and raw predictions."""
    if split not in {"development", "comparison", "all"}:
        raise ValueError("split must be development, comparison or all")
    if top_k < 1:
        raise ValueError("top_k must be positive")
    if chunk_token_budget <= embedder.count_passage_tokens(""):
        raise ValueError("chunk_token_budget must leave room for passage text")
    if chunk_overlap_words < 0:
        raise ValueError("chunk_overlap_words must be nonnegative")
    summary = validate_dataset(dataset_dir)
    manifest_path = dataset_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text("utf-8"))
    dataset_dir = dataset_dir.resolve()
    documents = [
        extract_pdf(dataset_dir / item["path"]) for item in manifest["documents"]
    ]
    cases_path = dataset_dir / "cases.jsonl"
    cases = [json.loads(line) for line in cases_path.read_text("utf-8").splitlines()]
    selected = [case for case in cases if split == "all" or case["split"] == split]
    predictions: list[dict[str, Any]] = []
    for case in selected:
        started = perf_counter()
        try:
            hits = search_documents(
                documents,
                case["question"],
                embedder,
                top_k=top_k,
                chunk_token_budget=chunk_token_budget,
                chunk_overlap_words=chunk_overlap_words,
            )
            prediction: dict[str, Any] = {
                "case_id": case["id"],
                "observed_behavior": "not_run",
                "answer": "",
                "hits": [
                    {
                        "chunk_id": hit.chunk.chunk_id,
                        "document_id": hit.chunk.document_id,
                        "document_name": hit.chunk.document_name,
                        "page_number": hit.chunk.page_number,
                        "excerpt": hit.chunk.excerpt,
                        "score": hit.score,
                    }
                    for hit in hits
                ],
                "citations": [],
                "latency_ms": (perf_counter() - started) * 1000,
            }
        except (EmbeddingError, PdfError, OSError, ValueError) as exc:
            prediction = {
                "case_id": case["id"],
                "observed_behavior": "error",
                "answer": "",
                "hits": [],
                "citations": [],
                "latency_ms": (perf_counter() - started) * 1000,
                "error_stage": "retrieval",
                "error_type": type(exc).__name__,
            }
        predictions.append(prediction)

    configuration = {
        "created_at": datetime.now(UTC).isoformat(),
        "code_revision": code_revision,
        "dataset": {
            "corpus_version": summary.corpus_version,
            "cases_version": summary.cases_version,
            "manifest_sha256": _sha256(manifest_path),
            "cases_sha256": _sha256(cases_path),
            "split": split,
            "selected_cases": len(selected),
        },
        "environment": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
        },
        "retrieval": {
            "embedding_model": MODEL_ID,
            "embedding_revision": MODEL_REVISION,
            "ranking": "exact cosine similarity",
            "top_k": top_k,
            "chunk_token_budget": chunk_token_budget,
            "chunk_overlap_words": chunk_overlap_words,
        },
        "generation": {
            "status": "not_run",
            "reason": "retrieval-only baseline; no provider request was made",
        },
        "prediction_errors": sum(
            prediction["observed_behavior"] == "error" for prediction in predictions
        ),
    }
    return configuration, predictions


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
