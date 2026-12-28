from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Protocol

import numpy as np

from app.services.text_hygiene import split_sentences

if TYPE_CHECKING:
    from sentence_transformers import SentenceTransformer

MODEL_NAME = "intfloat/multilingual-e5-base"
MODEL_VERSION = "multilingual-e5-base/mean-chunks-v1"
TOKEN_BUDGET = 480  # below the model's 512 to leave room for special tokens and the prefix


class Embedder(Protocol):
    model_version: str

    def embed(self, text: str) -> list[float]: ...


def chunk_sentences(
    sentences: Sequence[str], count_tokens: Callable[[str], int], budget: int
) -> list[str]:
    """Greedily pack consecutive sentences into chunks of at most ``budget`` tokens."""
    chunks: list[str] = []
    current: list[str] = []
    used = 0
    for sentence in sentences:
        size = count_tokens(sentence)
        if current and used + size > budget:
            chunks.append(" ".join(current))
            current, used = [], 0
        current.append(sentence)
        used += size
    if current:
        chunks.append(" ".join(current))
    return chunks


class SentenceTransformerEmbedder:
    model_version = MODEL_VERSION

    def __init__(self, model_name: str = MODEL_NAME) -> None:
        self.model_name = model_name
        self._model: SentenceTransformer | None = None
        self._lock = threading.Lock()

    @property
    def model(self) -> SentenceTransformer:
        with self._lock:
            if self._model is None:
                from sentence_transformers import SentenceTransformer

                self._model = SentenceTransformer(self.model_name)
            return self._model

    def embed(self, text: str) -> list[float]:
        model = self.model
        tokenizer = model.tokenizer

        def count(chunk: str) -> int:
            return len(tokenizer.encode(chunk, add_special_tokens=False))

        chunks = chunk_sentences(split_sentences(text), count, TOKEN_BUDGET) or [text]
        vectors = model.encode(
            [f"passage: {c}" for c in chunks],
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        weights = np.array([max(count(c), 1) for c in chunks], dtype=np.float64)
        pooled = (vectors * weights[:, None]).sum(axis=0) / weights.sum()
        pooled /= np.linalg.norm(pooled)
        return [float(v) for v in pooled]
