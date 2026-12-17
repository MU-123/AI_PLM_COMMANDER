"""Unit tests for the RAG pipeline (vector store + loader)."""

from plm_commander.rag.embedder import (
    FallbackEmbeddingProvider,
    RealEmbeddingProvider,
    build_embedder,
)
from plm_commander.rag.loader import build_chunks, build_index
from plm_commander.rag.vector_store import VectorStore


def test_build_chunks_contains_all_sources():
    chunks = build_chunks()
    types = {c["metadata"]["doc_type"] for c in chunks}
    assert {"runbook", "sop", "historical_ticket", "teams_history", "engineer_notes"} <= types


def test_index_and_query_returns_relevant_hits(vector_store):
    assert vector_store.count() > 0
    hits = vector_store.query("CATIA check in failed connection timeout ENOVIA", top_k=3)
    assert hits, "expected at least one hit"
    assert all(h["metadata"] for h in hits)
    assert hits[0]["distance"] <= hits[-1]["distance"]


def test_query_scoped_to_incident(vector_store):
    hits = vector_store.query(
        "login authentication trouble", top_k=12, where={"incident": "INC0012346"}
    )
    assert hits
    assert all(h["metadata"]["incident"] == "INC0012346" for h in hits)


def test_query_unknown_incident_returns_empty(vector_store):
    hits = vector_store.query("anything", top_k=5, where={"incident": "INC9999999"})
    assert hits == []


def test_persistence_across_reopen(tmp_dir):
    store = VectorStore(persist_path=tmp_dir / "c", embedder=FallbackEmbeddingProvider())
    build_index(store)
    n = store.count()
    reopened = VectorStore(persist_path=tmp_dir / "c", embedder=FallbackEmbeddingProvider())
    assert reopened.count() == n


def test_embedder_backends_produce_vectors():
    texts = ["connection timeout while accessing ENOVIA", "restart the connector"]
    for backend in (FallbackEmbeddingProvider(), RealEmbeddingProvider()):
        vecs = backend(texts)
        assert len(vecs) == 2
        assert len(vecs[0]) > 0
        # numpy float32 is not a python float; verify numeric conversion works
        assert all(float(v) == v for v in vecs[0])


def test_real_embedder_initialization_failure_uses_fallback(monkeypatch):
    class FailingEmbeddingProvider:
        def __init__(self):
            raise RuntimeError("ONNX unavailable")

    monkeypatch.setattr(
        "plm_commander.rag.embedder.RealEmbeddingProvider",
        FailingEmbeddingProvider,
    )

    embedder = build_embedder("real")

    assert isinstance(embedder, FallbackEmbeddingProvider)
    assert len(embedder(["ENOVIA connection timeout"])[0]) == 384


def test_real_embedder_validation_failure_uses_fallback(monkeypatch):
    class FailingEmbeddingProvider:
        def __call__(self, texts: list[str]) -> list[list[float]]:
            raise RuntimeError("ONNX inference unavailable")

    monkeypatch.setattr(
        "plm_commander.rag.embedder.RealEmbeddingProvider",
        FailingEmbeddingProvider,
    )

    embedder = build_embedder("real")

    assert isinstance(embedder, FallbackEmbeddingProvider)
    assert len(embedder(["ENOVIA connection timeout"])[0]) == 384


def test_real_embedder_truncates_when_tokenizer_api_is_missing(monkeypatch):
    import tokenizers

    installed_tokenizer = tokenizers.Tokenizer

    class TokenizerWithoutTruncation:
        @classmethod
        def from_file(cls, path):
            return cls(installed_tokenizer.from_file(path))

        def encode(self, text):
            return self._tokenizer.encode(text)

        def enable_padding(self, **kwargs):
            self._tokenizer.enable_padding(**kwargs)

        def __init__(self, tokenizer):
            self._tokenizer = tokenizer

    monkeypatch.setattr(tokenizers, "Tokenizer", TokenizerWithoutTruncation)
    vectors = RealEmbeddingProvider()(["ENOVIA " + "timeout " * 400])

    assert len(vectors) == 1
    assert len(vectors[0]) == 384


def test_real_embeddings_support_truncation_and_semantic_chroma_retrieval(tmp_dir):
    store = VectorStore(
        persist_path=tmp_dir / "real-chroma",
        embedder=RealEmbeddingProvider(),
    )
    store.build_index(
        [
            {
                "text": (
                    "ENOVIA connector timeout blocks CATIA check-in. "
                    "Restart the connector service and verify connectivity. "
                    + "Routine system maintenance details. " * 300
                ),
                "metadata": {"source": "enovia-runbook.md"},
            },
            {
                "text": (
                    "Reset the portal password when a user cannot authenticate."
                ),
                "metadata": {"source": "authentication-sop.md"},
            },
        ]
    )

    hits = store.query(
        "How can I resolve an ENOVIA connector timeout during CATIA check-in?",
        top_k=2,
    )

    assert hits
    assert hits[0]["metadata"]["source"] == "enovia-runbook.md"