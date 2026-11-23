"""Run the pinned multilingual E5 model locally using its CPU ONNX export."""

from collections.abc import Sequence

import numpy as np
from onnxruntime import InferenceSession  # type: ignore[import-untyped]
from tokenizers import Tokenizer

MODEL_ID = "intfloat/multilingual-e5-small"
MODEL_REVISION = "ccc66d3bcd826f577e26b9a4072cc5fe3a7ad6a3"
MODEL_TOKEN_LIMIT = 512
BATCH_SIZE = 16
QUERY_PREFIX = "query: "
PASSAGE_PREFIX = "passage: "


class EmbeddingError(RuntimeError):
    """The embedding model or its artifacts could not be used."""


class E5Encoder:
    def __init__(self, tokenizer: Tokenizer, session: InferenceSession) -> None:
        self._tokenizer = tokenizer
        self._session = session
        self._input_names = tuple(node.name for node in session.get_inputs())

    @classmethod
    def load(cls) -> "E5Encoder":
        try:
            # Hugging Face resolves cache and offline settings at import time.
            from huggingface_hub import hf_hub_download

            tokenizer_path = hf_hub_download(
                MODEL_ID, "onnx/tokenizer.json", revision=MODEL_REVISION, token=False
            )
            model_path = hf_hub_download(
                MODEL_ID, "onnx/model.onnx", revision=MODEL_REVISION, token=False
            )
            tokenizer = Tokenizer.from_file(tokenizer_path)
            pad_id = tokenizer.token_to_id("<pad>")
            if pad_id is None:
                raise ValueError("model tokenizer is missing its padding token")
            tokenizer.no_truncation()
            tokenizer.enable_padding(pad_id=pad_id, pad_token="<pad>")
            session = InferenceSession(model_path, providers=["CPUExecutionProvider"])
            return cls(tokenizer, session)
        except Exception as exc:
            raise EmbeddingError(
                f"could not load {MODEL_ID} ({type(exc).__name__})"
            ) from exc

    def count_passage_tokens(self, text: str) -> int:
        return len(self._tokenizer.encode(PASSAGE_PREFIX + text).ids)

    def embed_query(self, text: str) -> Sequence[float]:
        return self._embed_batch([QUERY_PREFIX + text])[0]

    def embed_passages(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        vectors: list[Sequence[float]] = []
        for start in range(0, len(texts), BATCH_SIZE):
            batch = texts[start : start + BATCH_SIZE]
            vectors.extend(self._embed_batch([PASSAGE_PREFIX + text for text in batch]))
        return vectors

    def _embed_batch(self, inputs: list[str]) -> list[list[float]]:
        encodings = self._tokenizer.encode_batch(inputs)
        if any(len(encoding.ids) > MODEL_TOKEN_LIMIT for encoding in encodings):
            raise ValueError(f"E5 input exceeds the {MODEL_TOKEN_LIMIT}-token limit")

        mask = np.asarray(
            [encoding.attention_mask for encoding in encodings], dtype=np.int64
        )
        model_inputs = {
            "attention_mask": mask,
            "input_ids": np.asarray(
                [encoding.ids for encoding in encodings], dtype=np.int64
            ),
            "token_type_ids": np.asarray(
                [encoding.type_ids for encoding in encodings], dtype=np.int64
            ),
        }
        try:
            outputs = self._session.run(
                ["last_hidden_state"],
                {name: model_inputs[name] for name in self._input_names},
            )
        except Exception as exc:
            raise EmbeddingError(f"E5 inference failed ({type(exc).__name__})") from exc

        hidden = np.asarray(outputs[0], dtype=np.float32)
        weights = mask[:, :, None].astype(np.float32)
        pooled = (hidden * weights).sum(axis=1) / weights.sum(axis=1)
        vectors: list[list[float]] = pooled.tolist()
        return vectors
