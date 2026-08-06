"""Embedding providers for the RAG pipeline.

Two interchangeable implementations:
  * RealEmbeddingProvider - uses Chroma's built-in ONNX MiniLM embedding
    function (all-MiniLM-L6-v2). Produces genuine semantic embeddings and is
    the default when the model can be downloaded.
  * FallbackEmbeddingProvider - deterministic lexical hashing embedder used
    when the ONNX model is unavailable (offline sandboxes). Not semantic, but
    keeps the pipeline fully functional for demos/tests.

Both satisfy the callable interface ChromaDB expects (callable taking
list[str] -> list[list[float]]), so the rest of the stack is agnostic.
"""

from __future__ import annotations

import hashlib
import re
from typing import Protocol

from loguru import logger

from plm_commander.config import settings

DEFAULT_EMBED_DIM = 384

_WORD_RE = re.compile(r"[\w]+")


class EmbeddingProvider(Protocol):
    """Protocol matching Chroma's embedding function call signature."""

    def __call__(self, input: list[str]) -> list[list[float]]:  # noqa: A002
        ...


class RealEmbeddingProvider:
    """ONNX MiniLM embeddings via Chroma's default embedding function."""

    def __init__(self) -> None:
        from chromadb.utils.embedding_functions import DefaultEmbeddingFunction

        self._fn = DefaultEmbeddingFunction()

    def __call__(self, input: list[str]) -> list[list[float]]:
        return self._fn(input)

    @property
    def name(self) -> str:
        return "miniLM-onnx"


class FallbackEmbeddingProvider:
    """Deterministic feature-hashing embedder (offline-safe)."""

    def __init__(self, dim: int = DEFAULT_EMBED_DIM) -> None:
        self.dim = dim

    def _embed_one(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        tokens = _WORD_RE.findall(text.lower())
        for tok in tokens:
            # signed feature hashing into the vector
            h = int(hashlib.md5(tok.encode("utf-8")).hexdigest(), 16)
            idx = h % self.dim
            sign = 1.0 if (h >> 60) % 2 == 0 else -1.0
            vec[idx] += sign
        denom = sum(abs(v) for v in vec) or 1.0
        # soft normalize, keep feature magnitude signal by position weight
        return [v / denom for v in vec]

    def __call__(self, input: list[str]) -> list[list[float]]:
        return [self._embed_one(t) for t in input]

    @property
    def name(self) -> str:
        return "fallback-hash"


def build_embedder(backend: str | None = None) -> EmbeddingProvider:
    backend = (backend or settings.embedding_backend).lower()
    if backend == "real":
        try:
            return RealEmbeddingProvider()
        except Exception as exc:  # pragma: no cover - depends on env
            logger.warning("Real embedder unavailable ({}), falling back", exc)
            return FallbackEmbeddingProvider()
    return FallbackEmbeddingProvider()