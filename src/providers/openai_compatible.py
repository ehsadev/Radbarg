"""HTTP adapter for OpenAI-compatible chat-completions endpoints."""

import json
import logging
import os
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from answers.application import (
    AnswerProvider,
    GenerationContext,
    InvalidProviderOutput,
    ProviderError,
    ProviderHTTPError,
    ProviderTimeout,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class OpenAICompatibleProvider(AnswerProvider):
    """Send bounded generation requests through a compatible HTTP API."""

    endpoint: str
    model: str
    api_key: str | None = None
    timeout_seconds: float = 30.0
    debug_logging: bool = True
    max_output_tokens: int | None = None
    response_byte_limit: int | None = None

    @classmethod
    def from_environment(cls) -> "OpenAICompatibleProvider":
        endpoint = os.environ.get(
            "RADBARG_LLM_ENDPOINT", "https://api.openai.com/v1/chat/completions"
        )
        model = os.environ.get("RADBARG_LLM_MODEL", "gpt-4o-mini")
        api_key = os.environ.get("RADBARG_LLM_API_KEY")
        timeout = float(os.environ.get("RADBARG_LLM_TIMEOUT", "30"))
        if timeout <= 0:
            raise ValueError("RADBARG_LLM_TIMEOUT must be positive")
        return cls(endpoint, model, api_key, timeout)

    def generate(self, context: GenerationContext) -> str:
        system = context.system_message
        user = context.to_prompt()
        parameters: dict[str, object] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "response_format": {"type": "json_object"},
        }
        if self.max_output_tokens is not None:
            parameters["max_tokens"] = self.max_output_tokens
        payload = json.dumps(parameters).encode()
        request = Request(
            self.endpoint,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        if self.api_key:
            request.add_unredirected_header("Authorization", f"Bearer {self.api_key}")
        debug = self.debug_logging and os.environ.get("DEBUG", "").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        if debug:
            logger.warning(
                "LLM request: endpoint=%s model=%s method=POST messages=%s "
                "prompt_bytes=%d api_key_configured=%s",
                self.endpoint,
                self.model,
                ["system", "user"],
                len(system.encode("utf-8")) + len(user.encode("utf-8")),
                bool(self.api_key),
            )
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                limit = self.response_byte_limit
                content_bytes = (
                    response.read() if limit is None else response.read(limit + 1)
                )
                if limit is not None and len(content_bytes) > limit:
                    raise InvalidProviderOutput("provider response exceeds byte limit")
                body = json.loads(content_bytes)
        except TimeoutError as exc:
            raise ProviderTimeout("model provider timed out") from exc
        except HTTPError as exc:
            if debug:
                try:
                    error_body = exc.read(8192).decode("utf-8", errors="replace")
                except OSError:
                    error_body = "<could not read response body>"
                logger.error(
                    "LLM HTTP error: status=%d reason=%s response_body=%s",
                    exc.code,
                    exc.reason,
                    error_body,
                )
            raise ProviderHTTPError(exc.code) from exc
        except (URLError, OSError) as exc:
            if isinstance(exc, URLError) and isinstance(exc.reason, TimeoutError):
                raise ProviderTimeout("model provider timed out") from exc
            raise ProviderError("model provider request failed") from exc
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise InvalidProviderOutput(
                "provider returned invalid JSON envelope"
            ) from exc
        try:
            content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise InvalidProviderOutput(
                "provider response is missing message content"
            ) from exc
        if not isinstance(content, str):
            raise InvalidProviderOutput("provider message content must be text")
        return content
