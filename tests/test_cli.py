import os
import subprocess
import sys
from collections.abc import Sequence
from importlib.metadata import version
from pathlib import Path

import pytest

import cli.main as cli
from answers.application import AnswerProvider, GenerationContext
from cli.main import main
from ingestion.pdf import ExtractedDocument, PageText

CORPUS = Path(__file__).resolve().parents[1] / "data" / "m1"


def test_default_command_displays_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert "usage: radbarg" in capsys.readouterr().out


def test_version_reports_installed_distribution(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])

    assert exit_info.value.code == 0
    assert capsys.readouterr().out.strip() == f"radbarg {version('radbarg')}"


def test_extract_prints_raw_pages_and_reports_skipped_pages(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["extract", str(CORPUS / "fa-observatory.pdf")]) == 0

    output = capsys.readouterr()
    assert "--- Page 1 ---" in output.out
    assert "--- Page 3 ---" in output.out
    assert "--- Page 2 ---" not in output.out
    assert "Saba" in output.out
    assert "page 2: skipped (no text)" in output.err


def test_search_validates_input_before_loading_model(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    args = ["search", str(tmp_path / "missing.pdf"), "--query", "question"]
    assert main(args) == 1
    assert "unreadable_file" in capsys.readouterr().err


def test_cli_configures_redirected_streams_as_utf8() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from cli.main import _configure_utf8; "
            "_configure_utf8(sys.stdout); print('رزرو')",
        ],
        capture_output=True,
        env={
            key: value for key, value in os.environ.items() if key != "PYTHONIOENCODING"
        },
        check=False,
    )
    assert result.returncode == 0
    assert "رزرو".encode() in result.stdout


def test_search_redirects_persian_output_in_subprocess() -> None:
    script = """
from collections.abc import Sequence
import cli.main as cli
from ingestion.pdf import PageText, ExtractedDocument

class Embedder:
    def count_passage_tokens(self, text: str) -> int:
        return len(text.split()) + 4
    def embed_query(self, text: str) -> Sequence[float]:
        return (1.0, 0.0)
    def embed_passages(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        return [(1.0, 0.0) for _ in texts]

document = ExtractedDocument('id', 'fa.pdf', (PageText(1, 'رزرو'),), ())
cli.extract_pdf = lambda path: document
cli._search = lambda documents, query, top_k: (
    __import__('retrieval.service', fromlist=['search_documents'])
    .search_documents(documents, query, Embedder(), top_k=top_k)
        and (print('رزرو') or 0)
)
raise SystemExit(cli.main(['search', 'unused.pdf', '--query', 'question']))
"""
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        env={
            key: value for key, value in os.environ.items() if key != "PYTHONIOENCODING"
        },
        check=False,
    )
    assert result.returncode == 0, result.stderr.decode()
    assert "رزرو".encode() in result.stdout


def test_answer_cli_displays_resolved_file_and_page_citation(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    class Encoder:
        def count_passage_tokens(self, text: str) -> int:
            return len(text.split())

        def embed_query(self, text: str) -> Sequence[float]:
            return (1.0, 0.0)

        def embed_passages(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
            return [(1.0, 0.0) for _ in texts]

    class Provider(AnswerProvider):
        def generate(self, context: GenerationContext) -> str:
            import json

            return json.dumps(
                {
                    "answer": "The observatory is open.",
                    "insufficient_evidence": False,
                    "citation_ids": [context.passages[0].chunk_id],
                }
            )

    document = ExtractedDocument(
        "doc-id", "observatory.pdf", (PageText(3, "Open daily."),), ()
    )
    monkeypatch.setattr(cli, "extract_pdf", lambda path: document)

    assert (
        cli._answer(
            [document], "When is it open?", 1, provider=Provider(), encoder=Encoder()
        )
        == 0
    )

    output = capsys.readouterr()
    assert "The observatory is open." in output.out
    assert "[observatory.pdf, page 3] Open daily." in output.out
