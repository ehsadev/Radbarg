from email.message import Message
from io import BytesIO
from unittest.mock import Mock
from urllib.error import HTTPError

import pytest

from answers.application import GenerationContext, ProviderHTTPError
from providers.openai_compatible import OpenAICompatibleProvider


def test_debug_http_error_logs_only_safe_metadata(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("DEBUG", "true")
    endpoint = "https://example.test/chat?token=endpoint-secret"
    response = BytesIO(b"private-provider-body")
    upstream = HTTPError(endpoint, 401, "private-reason", Message(), response)
    monkeypatch.setattr(
        "providers.openai_compatible.urlopen", Mock(side_effect=upstream)
    )
    context = GenerationContext("Question", (), 2, "private-prompt", "System")

    with pytest.raises(ProviderHTTPError):
        OpenAICompatibleProvider(endpoint, "model", "private-key").generate(context)

    assert response.closed
    assert "status=401" in caplog.text
    for secret in (
        "endpoint-secret",
        "private-provider-body",
        "private-reason",
        "private-key",
        "private-prompt",
    ):
        assert secret not in caplog.text
