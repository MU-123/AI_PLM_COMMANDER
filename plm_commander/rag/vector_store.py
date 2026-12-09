"""ChromaDB-backed vector store for the RAG pipeline.

Embeddings are computed by the injectable EmbeddingProvider and passed
explicitly to ChromaDB (via `embeddings=` / `query_embeddings=`), which keeps
the collection independent of how embeddings are produced. Chroma handles the
persistent HNSW index and similarity search; the embedding backend stays
swappable (ONNX MiniLM vs fallback hash).

The active embedding backend is remembered in a sidecar state file (not in
collection metadata, which ChromaDB locks for HNSW params).
"""

from __future__ import annotations

import json
from pathlib import Path

from loguru import logger

from plm_commander.config import settings
from plm_commander.rag.embedder import EmbeddingProvider, build_embedder

COLLECTION_NAME = "plm_knowledge"
_STATE_FILE = "index_state.json"


class VectorStore:
    """Persistent ChromaDB wrapper with pluggable embeddings."""

    def __init__(
        self,
        persist_path: Path | None = None,
        embedder: EmbeddingProvider | None = None,
        collection: str = COLLECTION_NAME,
    ) -> None:
        import chromadb

        self.persist_path = persist_path or settings.chroma_path
        self.embedder = embedder or build_embedder()
        self.persist_path.mkdir(parents=True, exist_ok=True)
        self._state_path = self.persist_path / _STATE_FILE
        self._client = chromadb.PersistentClient(path=str(self.persist_path))
        self._collection = self._client.get_or_create_collection(
            name=collection,
            metadata={"hnsw:space": "cosine"},
        )
        self._reset_if_needed()

    # -- state helpers ---------------------------------------------------
    def _read_state(self) -> dict:
        if self._state_path.exists():
            try:
                return json.loads(self._state_path.read_text(encoding="utf-8"))
            except Exception:  # pragma: no cover - defensive
                return {}
        return {}

    def _write_state(self, data: dict) -> None:
        self._state_path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def _reset_if_needed(self) -> None:
        state = self._read_state()
        stored = state.get("embedder")
        version = state.get("version")
        rebuild = (stored not in (None, self.embedder.name)) or (
            version != settings.knowledge_index_version
        )
        if rebuild and self._collection.count() > 0:
            logger.info(
                "Index outdated (embedder={} version={}), rebuilding", stored, version
            )
            self._recreate()

    def _recreate(self) -> None:
        self._client.delete_collection(self._collection.name)
        self._collection = self._client.get_or_create_collection(
            name=self._collection.name,
            metadata={"hnsw:space": "cosine"},
        )

    def is_empty(self) -> bool:
        return self._collection.count() == 0

    def count(self) -> int:
        return self._collection.count()

    def build_index(self, chunks: list[dict]) -> int:
        """Ingest chunk payloads {text, metadata} into the collection.

        Resets the collection for simplicity (the knowledge base is small),
        computes embeddings via the configured provider and stores them in
        ChromaDB.
        """
        self._reset_if_needed()
        if self._collection.count() > 0:
            self._recreate()

        ids = [f"chunk-{i}" for i in range(len(chunks))]
        docs = [c["text"] for c in chunks]
        metas = [dict(c.get("metadata", {})) for c in chunks]
        if docs:
            embeddings = self.embedder(docs)
            self._collection.add(
                ids=ids,
                embeddings=embeddings,
                documents=docs,
                metadatas=metas,
            )
        self._write_state(
            {
                "embedder": self.embedder.name,
                "chunks": len(chunks),
                "version": settings.knowledge_index_version,
            }
        )
        logger.info("Indexed {} chunks with embedder {}", len(chunks), self.embedder.name)
        return len(chunks)

    def query(
        self,
        text: str,
        top_k: int | None = None,
        where: dict | None = None,
    ) -> list[dict]:
        """Return top-k hits as {text, metadata, distance} dicts.

        A `where` constraint (metadata filter, e.g. {"incident": "INC0012345"})
        scopes retrieval to a specific knowledge package so only relevant
        documents can ever be returned.
        """
        top_k = top_k or settings.top_k
        if self.is_empty():
            return []
        kwargs: dict = {
            "query_embeddings": [self.embedder([text])[0]],
            # Chroma returns whatever the where-filter matches, possibly fewer
            # than requested.
            "n_results": min(max(top_k, 1), self._collection.count()),
        }
        if where:
            kwargs["where"] = self._chroma_where(where)
        res = self._collection.query(**kwargs)
        hits: list[dict] = []
        for doc, meta, dist in zip(
            (res["documents"] or [[]])[0],
            (res["metadatas"] or [[]])[0],
            (res["distances"] or [[]])[0],
        ):
            hits.append(
                {
                    "text": doc,
                    "metadata": meta or {},
                    "distance": float(dist),
                }
            )
        return hits

    @staticmethod
    def _chroma_where(where: dict) -> dict:
        """Convert flat metadata filters to ChromaDB's $and expression."""
        if "$and" in where or len(where) <= 1:
            return where
        return {"$and": [{key: value} for key, value in where.items()]}

    def clear(self) -> None:
        if self._collection.count() > 0:
            self._recreate()
        self._write_state({})