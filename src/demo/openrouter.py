"""OpenRouter key fallback and remote text embeddings for the local demo."""

import json
import os
from collections.abc import Callable, Sequence
from math import isfinite
from threading import Lock
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from answers.application import ProviderHTTPError
from ingestion.embeddings import EmbeddingError

BASE = "https://openrouter.ai/api/v1"
CHAT_ENDPOINT = BASE + "/chat/completions"
FREE_CHAT = (
    "google/gemma-4-26b-a4b-it:free",
    "google/gemma-4-31b-it:free",
    "openrouter/free",
)
FREE_EMBEDDINGS = {
    "nvidia/nemotron-3.5-embed-1b:free": 2048,
    "nvidia/nemotron-3.5-embed-8b:free": 4096,
}
MAX_KEYS = 5
_RETRY_STATUS = {401, 429, 502, 503, 504}


class OpenRouterKeys:
    def __init__(self) -> None:
        self._lock = Lock()
        env_keys = os.environ.get("RADBARG_OPENROUTER_API_KEYS", "").split(",")
        env_keys.append(os.environ.get("OPENROUTER_API_KEY", ""))
        if os.environ.get("RADBARG_LLM_ENDPOINT", "").rstrip("/") == CHAT_ENDPOINT:
            env_keys.append(os.environ.get("RADBARG_LLM_API_KEY", ""))
        self._environment = tuple(
            dict.fromkeys(key.strip() for key in env_keys if key.strip())
        )[:MAX_KEYS]
        self._session: tuple[str, ...] = ()
        self._preferred: str | None = None

    def add(self, key: str) -> None:
        if (
            not key.startswith("sk-or-")
            or not 16 <= len(key) <= 256
            or not key.isascii()
            or not key.isprintable()
            or any(char.isspace() for char in key)
        ):
            raise ValueError("Invalid OpenRouter key.")
        with self._lock:
            keys = self._environment + self._session
            if key in keys:
                return
            if len(keys) >= MAX_KEYS:
                raise ValueError("OpenRouter key limit reached.")
            self._session += (key,)

    def available(self) -> bool:
        with self._lock:
            return bool(self._environment or self._session)

    def request[T](self, operation: Callable[[str], T]) -> T:
        with self._lock:
            keys = self._environment + self._session
            preferred = self._preferred
        if not keys:
            raise ProviderHTTPError(401)
        if preferred is not None:
            keys = (preferred,) + tuple(key for key in keys if key != preferred)
        for attempt, key in enumerate(keys):
            try:
                result = operation(key)
            except ProviderHTTPError as exc:
                if exc.status not in _RETRY_STATUS or attempt == len(keys) - 1:
                    raise
            else:
                with self._lock:
                    self._preferred = key
                return result
        raise AssertionError("Each configured key must succeed or raise.")


class OpenRouterEncoder:
    def __init__(self, model: str, keys: OpenRouterKeys) -> None:
        self.model = model
        self.keys = keys

    def count_passage_tokens(self, text: str) -> int:
        return (len(text.encode("utf-8")) + 3) // 4

    def embed_query(self, text: str) -> Sequence[float]:
        return self._embed([text], "search_query")[0]

    def embed_passages(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        return [
            vector
            for start in range(0, len(texts), 16)
            for vector in self._embed(texts[start : start + 16], "search_document")
        ]

    def _embed(self, texts: Sequence[str], input_type: str) -> list[list[float]]:
        body = json.dumps(
            {
                "model": self.model,
                "input": list(texts),
                "input_type": input_type,
                "encoding_format": "float",
            }
        ).encode()

        def execute(key: str) -> list[list[float]]:
            request = Request(
                BASE + "/embeddings",
                data=body,
                headers={"Content-Type": "application/json"},
            )
            request.add_unredirected_header("Authorization", f"Bearer {key}")
            try:
                with urlopen(request, timeout=25) as response:
                    raw = response.read(4_194_305)
                if len(raw) > 4_194_304:
                    raise ValueError("Embedding response size exceeded.")
                rows = sorted(json.loads(raw)["data"], key=lambda row: row["index"])
                vectors = [row["embedding"] for row in rows]
                if [row["index"] for row in rows] != list(range(len(texts))) or any(
                    len(vector) != FREE_EMBEDDINGS[self.model]
                    or any(
                        type(value) not in {int, float} or not isfinite(value)
                        for value in vector
                    )
                    for vector in vectors
                ):
                    raise ValueError("Invalid embedding response.")
                return [[float(value) for value in vector] for vector in vectors]
            except HTTPError as exc:
                exc.close()
                raise ProviderHTTPError(exc.code) from None

        try:
            return self.keys.request(execute)
        except (
            ProviderHTTPError,
            URLError,
            OSError,
            ValueError,
            KeyError,
            TypeError,
            OverflowError,
        ) as exc:
            raise EmbeddingError("OpenRouter could not produce embeddings.") from exc
