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
from functools import cached_property
from typing import Any, Protocol

from loguru import logger

from plm_commander.config import settings

DEFAULT_EMBED_DIM = 384

_WORD_RE = re.compile(r"[\w]+")


class EmbeddingProvider(Protocol):
    """Protocol matching Chroma's embedding function call signature."""

    def __call__(self, input: list[str]) -> list[list[float]]:  # noqa: A002
        ...


class RealEmbeddingProvider:
    """ONNX MiniLM embeddings using Chroma's model and pooling implementation."""

    def __init__(self) -> None:
        from chromadb.utils.embedding_functions.onnx_mini_lm_l6_v2 import (
            ONNXMiniLM_L6_V2,
        )

        class CompatibleMiniLM(ONNXMiniLM_L6_V2):
            @cached_property
            def tokenizer(self) -> Any:
                tokenizer = self.Tokenizer.from_file(
                    str(
                        self.DOWNLOAD_PATH
                        / self.EXTRACTED_FOLDER_NAME
                        / "tokenizer.json"
                    )
                )
                tokenizer = _configure_truncation(
                    tokenizer,
                    max_length=self.max_tokens(),
                )
                tokenizer.enable_padding(
                    pad_id=0,
                    pad_token="[PAD]",
                    length=self.max_tokens(),
                )
                return tokenizer

        self._fn = CompatibleMiniLM()

    def __call__(self, input: list[str]) -> list[list[float]]:
        try:
            return self._fn(input)
        except Exception as exc:
            logger.exception(
                "Real MiniLM embedding failed for {} document(s)",
                len(input),
            )
            raise RuntimeError(f"Real MiniLM embedding failed: {exc}") from exc

    @property
    def name(self) -> str:
        return "miniLM-onnx"


class _TruncatingTokenizer:
    def __init__(self, tokenizer: Any, max_length: int) -> None:
        self._tokenizer = tokenizer
        self._max_length = max_length

    def encode(self, text: str) -> Any:
        encoding = self._tokenizer.encode(text)
        if len(encoding.ids) > self._max_length:
            encoding.truncate(self._max_length)
        return encoding

    def enable_padding(self, **kwargs: Any) -> None:
        self._tokenizer.enable_padding(**kwargs)


def _configure_truncation(tokenizer: Any, max_length: int) -> Any:
    enable_truncation = getattr(tokenizer, "enable_truncation", None)
    if callable(enable_truncation):
        enable_truncation(max_length=max_length)
        return tokenizer
    return _TruncatingTokenizer(tokenizer, max_length)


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
            embedder = RealEmbeddingProvider()
            embedder(["SupportPilot embedding health check"])
            return embedder
        except Exception as exc:  # pragma: no cover - depends on env
            logger.exception(
                "Real embedder initialization or validation failed ({}); "
                "using fallback hashing",
                exc,
            )
            return FallbackEmbeddingProvider()
    return FallbackEmbeddingProvider()