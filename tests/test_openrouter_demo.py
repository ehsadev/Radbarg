import json
from email.message import Message
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request

import pytest

from demo import DemoService
from demo.openrouter import FREE_CHAT, FREE_EMBEDDINGS

PRIMARY = "sk-or-test-primary"
BACKUP = "sk-or-test-backup"


def test_openrouter_models_and_retries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RADBARG_OPENROUTER_API_KEYS", "")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("RADBARG_LLM_ENDPOINT", raising=False)
    service = DemoService(tmp_path)
    assert not set(FREE_EMBEDDINGS).intersection(
        model["id"] for model in service.models()["embedding"]
    )
    service.add_openrouter_key(PRIMARY)
    service.add_openrouter_key(BACKUP)
    models = service.models()
    assert set(FREE_CHAT) <= {model["id"] for model in models["generation"]}
    assert set(FREE_EMBEDDINGS) <= {model["id"] for model in models["embedding"]}
    assert PRIMARY not in json.dumps(models)
    calls: list[tuple[str, str]] = []
    model = next(iter(FREE_EMBEDDINGS))

    def embed(request: Request, *, timeout: float) -> BytesIO:
        assert isinstance(request.data, bytes) and request.full_url.endswith(
            "/embeddings"
        )
        payload = json.loads(request.data)
        assert payload["model"] == model
        mode = payload["input_type"]
        key = request.get_header("Authorization")
        assert key is not None
        calls.append((mode, key))
        if key == f"Bearer {PRIMARY}":
            raise HTTPError(request.full_url, 401, "unauthorized", Message(), None)
        size = FREE_EMBEDDINGS[model]
        data = [
            {"index": i, "embedding": [1.0] + [0.0] * (size - 1)}
            for i in reversed(range(len(payload["input"])))
        ]
        return BytesIO(json.dumps({"data": data}).encode())

    def generate(request: Request, *, timeout: float) -> BytesIO:
        assert isinstance(request.data, bytes) and request.full_url.endswith(
            "/chat/completions"
        )
        payload = json.loads(request.data)
        assert payload["model"] == FREE_CHAT[0]
        key = request.get_header("Authorization")
        assert key is not None
        calls.append(("chat", key))
        if key == f"Bearer {BACKUP}":
            raise HTTPError(request.full_url, 429, "rate limit", Message(), None)
        content = json.dumps(
            {"answer": "", "insufficient_evidence": True, "citation_ids": []}
        )
        return BytesIO(
            json.dumps({"choices": [{"message": {"content": content}}]}).encode()
        )

    monkeypatch.setattr("demo.openrouter.urlopen", embed)
    monkeypatch.setattr("providers.openai_compatible.urlopen", generate)
    sample = Path(__file__).resolve().parents[1] / "data/m1/en-library.pdf"
    uploaded = service.upload(
        sample.name, sample.read_bytes(), model, lambda stage: None
    )
    assert uploaded["preview"]["dimensions"] == FREE_EMBEDDINGS[model]
    result = service.ask(
        "How many books?", [uploaded["id"]], model, FREE_CHAT[0], lambda stage: None
    )
    assert result["insufficient_evidence"]
    assert result["preview"]["hits"][0]["page_number"] in {1, 2}
    assert calls == [
        ("search_document", f"Bearer {PRIMARY}"),
        ("search_document", f"Bearer {BACKUP}"),
        ("search_query", f"Bearer {BACKUP}"),
        ("chat", f"Bearer {BACKUP}"),
        ("chat", f"Bearer {PRIMARY}"),
    ]
