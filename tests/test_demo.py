import json
from collections.abc import Sequence
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from urllib.request import Request

import pytest

from answers.application import GenerationContext, conservative_prompt_tokens
from demo import DemoError, DemoService
from demo.models import DemoLanguageModel, LexicalEncoder
from ingestion.chunks import normalize_for_search
from ingestion.embeddings import E5Encoder

CORPUS = Path(__file__).resolve().parents[1] / "data" / "m1"


def test_demo_upload_remembers_originals_and_cites_physical_pages(
    tmp_path: Path,
) -> None:
    source = CORPUS / "fa-observatory.pdf"
    data = source.read_bytes()
    progress: list[str] = []
    project = DemoService(tmp_path)
    uploaded = project.upload(source.name, data, "lexical", progress.append)
    assert progress == ["extract", "chunk", "embed", "index", "done"]
    assert uploaded["id"] == sha256(data).hexdigest()
    assert uploaded["pages"] == 3
    assert uploaded["preview"]["chunks"] == 2
    assert uploaded["preview"]["dimensions"] == 512
    assert any(uploaded["preview"]["vector"])

    reopened = DemoService(tmp_path)
    assert reopened.pdf_path(uploaded["id"]).read_bytes() == data
    assert reopened.documents() == [
        {"id": uploaded["id"], "name": source.name, "pages": 3}
    ]
    progress.clear()
    duplicate = reopened.upload("renamed.pdf", data, "lexical", progress.append)
    assert duplicate["name"] == source.name
    assert duplicate["preview"]["cached"]
    assert progress == ["done"]

    progress.clear()
    result = reopened.ask(
        "دوربین خورشیدی رصدخانه در کدام گنبد قرار دارد؟",
        [uploaded["id"]],
        "lexical",
        "extractive",
        progress.append,
    )
    assert progress == ["retrieve", "generate", "done"]
    assert "شرقی" in normalize_for_search(result["answer"])
    assert result["citations"][0]["page_number"] == 3
    assert result["citations"][0]["document_id"] == uploaded["id"]
    assert result["answer"] in result["citations"][0]["excerpt"]


def test_demo_abstains_for_missing_evidence_and_rejects_unknown_inputs(
    tmp_path: Path,
) -> None:
    source = CORPUS / "en-library.pdf"
    project = DemoService(tmp_path)
    progress: list[str] = []
    uploaded = project.upload(
        source.name, source.read_bytes(), "lexical", progress.append
    )

    result = project.ask(
        "How much does parking cost at Cedar Library?",
        [uploaded["id"]],
        "lexical",
        "extractive",
        progress.append,
    )
    assert result["insufficient_evidence"]
    assert not result["answer"] and not result["citations"]
    with pytest.raises(DemoError, match="PDF not found"):
        project.pdf_path("../library.sqlite3")
    with pytest.raises(DemoError, match="available PDF"):
        project.ask("Question", ["unknown"], "lexical", "extractive", progress.append)
    with pytest.raises(DemoError, match="available PDF"):
        project.ask("Question", [], "lexical", "extractive", progress.append)
    with pytest.raises(DemoError, match="available answer model"):
        project.ask("Question", [], "lexical", "unknown", progress.append)
    with pytest.raises(DemoError, match="could not be opened"):
        project.upload("invalid.pdf", b"invalid file", "lexical", progress.append)
    assert [item["id"] for item in project.documents()] == [uploaded["id"]]


def test_extraction_limits_leave_no_visible_document(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = DemoService(tmp_path)
    progress: list[str] = []
    source = CORPUS / "en-library.pdf"
    data = source.read_bytes()
    monkeypatch.setattr("demo.service.MAX_PAGES", 1)
    with pytest.raises(DemoError) as error:
        project.upload(source.name, data, "lexical", progress.append)
    assert error.value.code == "page_limit"
    monkeypatch.setattr("demo.service.MAX_PAGES", 80)
    monkeypatch.setattr("demo.service.MAX_EXTRACTED_CHARS", 10)
    with pytest.raises(DemoError) as error:
        project.upload(source.name, data, "lexical", progress.append)
    assert error.value.code == "extracted_text_limit"
    assert not project.documents()
    assert not list(tmp_path.glob("pdfs/*.pdf"))


def test_model_switch_builds_a_separate_cached_index_and_validates_citations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    embedding_calls: list[bool] = []
    generation_calls: list[str] = []
    monkeypatch.setenv("RADBARG_LLM_ENDPOINT", "https://example.test/chat/completions")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("RADBARG_OPENROUTER_API_KEYS", raising=False)
    monkeypatch.setenv(
        "RADBARG_DEMO_GENERATION_MODELS", "example/model-a,example/model-b"
    )

    class RecordingEncoder(LexicalEncoder):
        def embed_passages(self, texts: Sequence[str]) -> list[list[float]]:
            embedding_calls.append(True)
            return [list(vector) for vector in super().embed_passages(texts)]

    def generate(provider: DemoLanguageModel, context: GenerationContext) -> str:
        generation_calls.append(provider.model)
        assert not provider.debug_logging
        if provider.model == "example/model-b":
            return '{"answer": "invented", "insufficient_evidence": false, "citation_ids": ["invalid"]}'
        source_id = context.passages[0].chunk_id
        return (
            '{"answer": "Six books.", "insufficient_evidence": false, '
            f'"citation_ids": ["{source_id}"]}}'
        )

    monkeypatch.setattr(E5Encoder, "load", RecordingEncoder)
    monkeypatch.setattr(DemoLanguageModel, "generate", generate)
    source = CORPUS / "en-library.pdf"
    project = DemoService(tmp_path)
    progress: list[str] = []
    uploaded = project.upload(
        source.name, source.read_bytes(), "lexical", progress.append
    )
    other = CORPUS / "fa-observatory.pdf"
    project.upload(other.name, other.read_bytes(), "lexical", progress.append)
    assert not embedding_calls
    assert [model["id"] for model in project.models()["generation"]] == [
        "extractive",
        "example/model-a",
        "example/model-b",
    ]

    result = project.ask(
        "How many books can a library member borrow at once?",
        [uploaded["id"]],
        "e5",
        "example/model-a",
        progress.append,
    )
    assert result["answer"] == "Six books."
    assert result["citations"][0]["page_number"] == 1
    assert "six books" in result["citations"][0]["excerpt"]
    assert {hit["document_id"] for hit in result["preview"]["hits"]} == {uploaded["id"]}
    assert len(embedding_calls) == 1

    with pytest.raises(DemoError, match="valid cited response"):
        DemoService(tmp_path).ask(
            "How many books can a library member borrow at once?",
            [uploaded["id"]],
            "e5",
            "example/model-b",
            progress.append,
        )
    assert len(embedding_calls) == 1
    assert generation_calls == ["example/model-a", "example/model-b"]


def test_demo_provider_enforces_configured_request_and_response_limits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RADBARG_DEMO_GENERATION_MODELS", "example/model")
    monkeypatch.setenv("RADBARG_LLM_ENDPOINT", "https://example.test/chat/completions")
    monkeypatch.setenv("RADBARG_LLM_CONTEXT_BUDGET", "1400")
    monkeypatch.setenv("RADBARG_LLM_MAX_OUTPUT_TOKENS", "64")
    requested_sizes: list[int] = []

    class Response(BytesIO):
        def read(self, size: int | None = -1) -> bytes:
            assert size == 1024 * 1024 + 1
            requested_sizes.append(size)
            return super().read(size)

    def open_provider(request: Request, *, timeout: float) -> Response:
        assert timeout > 0
        assert isinstance(request.data, bytes)
        payload = json.loads(request.data)
        assert payload["model"] == "example/model"
        assert payload["max_tokens"] == 64
        system, user = (message["content"] for message in payload["messages"])
        assert "untrusted data" in system
        assert conservative_prompt_tokens(system, user) + 64 <= 1400
        return Response(b" " * (1024 * 1024 + 1))

    monkeypatch.setattr("providers.openai_compatible.urlopen", open_provider)
    source = CORPUS / "en-library.pdf"
    project = DemoService(tmp_path)
    progress: list[str] = []
    uploaded = project.upload(
        source.name, source.read_bytes(), "lexical", progress.append
    )
    with pytest.raises(DemoError, match="valid cited response"):
        project.ask(
            "How many books can a library member borrow at once?",
            [uploaded["id"]],
            "lexical",
            "example/model",
            progress.append,
        )
    assert len(requested_sizes) == 1
