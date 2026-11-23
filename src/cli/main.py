"""Command-line entry point for Radbarg."""

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Sequence
from importlib.metadata import version
from pathlib import Path
from typing import TextIO

from dotenv import load_dotenv

from answers.application import AnswerProvider
from ingestion.pdf import ExtractedDocument, PdfError, extract_pdf
from retrieval.service import Embedder, search_documents

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _report_skipped_pages(document: ExtractedDocument) -> None:
    for page in document.skipped_pages:
        reason = "may need OCR" if page.reason == "ocr_required" else "no text"
        print(
            f"{document.document_name}, page {page.page_number}: skipped ({reason})",
            file=sys.stderr,
        )


def _configure_utf8(stream: TextIO) -> None:
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")


def _show_pages(document: ExtractedDocument) -> None:
    print(f"{document.document_name} ({document.document_id})")
    for page in document.pages:
        print(f"--- Page {page.page_number} ---")
        print(page.raw_text, end="" if page.raw_text.endswith("\n") else "\n")


def _search(documents: Sequence[ExtractedDocument], query: str, top_k: int) -> int:
    from ingestion.embeddings import E5Encoder, EmbeddingError

    try:
        hits = search_documents(documents, query, E5Encoder.load(), top_k=top_k)
    except (EmbeddingError, ValueError) as exc:
        print(f"search: {exc}", file=sys.stderr)
        return 1

    for rank, hit in enumerate(hits, start=1):
        chunk = hit.chunk
        print(
            f"{rank}. {chunk.document_name} | page {chunk.page_number} | {hit.score:.4f}"
        )
        print(chunk.excerpt)
        print()
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    # Load project configuration before initializing the local model or provider.
    load_dotenv(PROJECT_ROOT / ".env")
    if os.environ.get("HF_HUB_CACHE") == "data/local/huggingface/hub":
        os.environ["HF_HUB_CACHE"] = str(
            PROJECT_ROOT / "data" / "local" / "huggingface" / "hub"
        )
    # CLI text is UTF-8 even when Windows redirects streams using its legacy
    # console code page (for example, when called from a subprocess).
    _configure_utf8(sys.stdout)
    _configure_utf8(sys.stderr)
    parser = argparse.ArgumentParser(
        prog="radbarg",
        description="Persian and English PDF question answering with page citations.",
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {version('radbarg')}"
    )
    subparsers = parser.add_subparsers(dest="command")
    extract_parser = subparsers.add_parser("extract", help="Show raw text by PDF page.")
    extract_parser.add_argument("pdf", type=Path, nargs=1)
    search_parser = subparsers.add_parser(
        "search", help="Rank passages from local PDFs."
    )
    search_parser.add_argument("pdf", type=Path, nargs="+")
    search_parser.add_argument("--query", required=True)
    search_parser.add_argument("--top-k", type=int, default=5)
    search_parser.add_argument(
        "--answer",
        action="store_true",
        help="Generate a cited answer using a configured model provider.",
    )
    evaluation_parser = subparsers.add_parser(
        "evaluate", help="Validate or run a versioned evaluation dataset."
    )
    evaluation_commands = evaluation_parser.add_subparsers(
        dest="evaluation_command", required=True
    )
    validate_parser = evaluation_commands.add_parser(
        "validate", help="Validate dataset schema, hashes, pages and evidence."
    )
    validate_parser.add_argument("dataset", type=Path)
    score_parser = evaluation_commands.add_parser(
        "score", help="Score a complete JSONL prediction file against a dataset."
    )
    score_parser.add_argument("dataset", type=Path)
    score_parser.add_argument("predictions", type=Path)
    score_parser.add_argument("--top-k", type=int, default=5)
    score_parser.add_argument(
        "--split", choices=("all", "development", "comparison"), default="all"
    )
    score_parser.add_argument("--output", type=Path)
    retrieval_parser = evaluation_commands.add_parser(
        "retrieve", help="Run local retrieval for a dataset split (no LLM calls)."
    )
    retrieval_parser.add_argument("dataset", type=Path)
    retrieval_parser.add_argument(
        "--split", choices=("development", "comparison", "all"), default="comparison"
    )
    retrieval_parser.add_argument("--top-k", type=int, default=5)
    retrieval_parser.add_argument("--chunk-token-budget", type=int, default=256)
    retrieval_parser.add_argument("--chunk-overlap-words", type=int, default=24)
    retrieval_parser.add_argument("--output", type=Path, required=True)
    retrieval_parser.add_argument("--config-output", type=Path, required=True)

    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0

    if args.command == "evaluate":
        from evaluation.datasets import DatasetValidationError, validate_dataset
        from ingestion.embeddings import EmbeddingError

        try:
            summary = validate_dataset(args.dataset)
            if args.evaluation_command == "validate":
                print(json.dumps(summary.__dict__, ensure_ascii=False, indent=2))
                return 0
            if args.evaluation_command == "retrieve":
                from evaluation.benchmark import run_retrieval_cases
                from ingestion.embeddings import E5Encoder

                revision = (
                    subprocess.run(
                        ["git", "rev-parse", "HEAD"],
                        cwd=PROJECT_ROOT,
                        check=False,
                        capture_output=True,
                        text=True,
                    ).stdout.strip()
                    or "unknown"
                )
                configuration, predictions = run_retrieval_cases(
                    args.dataset,
                    E5Encoder.load(),
                    split=args.split,
                    top_k=args.top_k,
                    chunk_token_budget=args.chunk_token_budget,
                    chunk_overlap_words=args.chunk_overlap_words,
                    code_revision=revision,
                )
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.config_output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(
                    "".join(
                        json.dumps(item, ensure_ascii=False, separators=(",", ":"))
                        + "\n"
                        for item in predictions
                    ),
                    encoding="utf-8",
                )
                args.config_output.write_text(
                    json.dumps(configuration, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
                print(
                    f"wrote {len(predictions)} retrieval predictions to {args.output} "
                    f"and run configuration to {args.config_output}"
                )
                return 0
            from evaluation.scoring import PredictionValidationError, score_run

            if args.top_k < 1:
                raise ValueError("--top-k must be positive")
            cases = [
                json.loads(line)
                for line in (args.dataset / "cases.jsonl")
                .read_text("utf-8")
                .splitlines()
            ]
            prediction_lines = args.predictions.read_text("utf-8").splitlines()
            predictions = [json.loads(line) for line in prediction_lines]
            if any(not isinstance(item, dict) for item in predictions):
                raise PredictionValidationError(
                    "every prediction line must contain a JSON object"
                )
            report = score_run(
                cases,
                predictions,
                top_k=args.top_k,
                dataset_version=summary.cases_version,
                split=None if args.split == "all" else args.split,
            )
            rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
            if args.output is None:
                print(rendered, end="")
            else:
                args.output.write_text(rendered, encoding="utf-8")
                print(f"wrote evaluation report to {args.output}")
            return 0
        except (
            DatasetValidationError,
            EmbeddingError,
            PdfError,
            OSError,
            ValueError,
        ) as exc:
            print(f"evaluation dataset error: {exc}", file=sys.stderr)
            return 1
        print(json.dumps(summary.__dict__, ensure_ascii=False, indent=2))
        return 0

    if args.command == "search" and (args.top_k < 1 or not args.query.strip()):
        search_parser.error("--query must contain text and --top-k must be positive")

    try:
        documents = [extract_pdf(path) for path in args.pdf]
    except PdfError as exc:
        print(f"{exc.kind}: {exc}", file=sys.stderr)
        return 1

    for document in documents:
        _report_skipped_pages(document)
    if args.command == "search":
        if args.answer:
            return _answer(documents, args.query, args.top_k)
        return _search(documents, args.query, args.top_k)

    _show_pages(documents[0])
    return 0


def _answer(
    documents: Sequence[ExtractedDocument],
    query: str,
    top_k: int,
    *,
    provider: AnswerProvider | None = None,
    encoder: Embedder | None = None,
) -> int:
    from answers.application import (
        AnsweredAnswer,
        InsufficientEvidence,
        ProviderError,
        answer_question,
    )
    from ingestion.embeddings import E5Encoder
    from providers.openai_compatible import OpenAICompatibleProvider

    try:
        active_encoder = encoder or E5Encoder.load()
        hits = search_documents(documents, query, active_encoder, top_k=top_k)
        active_provider = provider or OpenAICompatibleProvider.from_environment()
        result = answer_question(
            query,
            hits,
            active_provider,
            max_tokens=int(os.environ.get("RADBARG_LLM_CONTEXT_BUDGET", "4096")),
            reserved_output_tokens=int(
                os.environ.get("RADBARG_LLM_MAX_OUTPUT_TOKENS", "512")
            ),
        )
    except (ProviderError, ValueError, OSError) as exc:
        print(f"answer error: {exc}", file=sys.stderr)
        return 1
    if isinstance(result, InsufficientEvidence):
        print("Insufficient evidence to answer from the retrieved passages.")
        return 0
    assert isinstance(result, AnsweredAnswer)
    print(result.answer)
    for source in result.citations:
        print(f"[{source.document_name}, page {source.page_number}] {source.excerpt}")
    return 0
