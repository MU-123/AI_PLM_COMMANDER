"""Knowledge (RAG) agent.

Embeds the incident and queries the ChromaDB vector store, translating raw
vector hits into structured KnowledgeHit records with similarity scores and
source metadata.
"""

from __future__ import annotations

from loguru import logger

from plm_commander.agents.base import Agent
from plm_commander.models import (
    AnalysisResult,
    EventStatus,
    KnowledgeHit,
    KnowledgeResult,
    KnowledgeSourceType,
)
from plm_commander.rag.loader import build_index
from plm_commander.rag.vector_store import VectorStore

_DOC_TYPE_MAP = {
    "runbook": KnowledgeSourceType.RUNBOOK,
    "sop": KnowledgeSourceType.SOP,
    "historical_ticket": KnowledgeSourceType.HISTORICAL_TICKET,
    "teams_history": KnowledgeSourceType.TEAMS_HISTORY,
    "engineer_notes": KnowledgeSourceType.ENGINEER_NOTES,
}

# ask for enough so each doc type in the incident package has a chance to rank
_QUERY_TOP_K = 12


class KnowledgeRagAgent(Agent):
    name = "Knowledge RAG"

    def __init__(self, store: VectorStore | None = None) -> None:
        # If no store passed, use the persistent default and lazily ensure
        # the index exists.
        self._store = store
        self._owned_store = store is None
        self._initialized = store is not None

    def _ensure_store(self) -> VectorStore:
        if self._store is None:
            self._store = VectorStore()
        if not self._initialized:
            if self._store.is_empty():
                build_index(self._store)
            self._initialized = True
        return self._store

    def build_query(self, ctx: AnalysisResult) -> str:
        inc = ctx.incident
        return (
            f"{inc.title} {inc.category} {inc.subcategory} {inc.short_description} "
            f"{inc.description} "
            f"{ctx.log_analysis.primary_error.error_type if ctx.log_analysis.primary_error else ''}"
        )

    def _to_hits(self, vectors: list[dict]) -> list[KnowledgeHit]:
        hits: list[KnowledgeHit] = []
        for v in vectors:
            meta = v.get("metadata", {})
            doc_type = _DOC_TYPE_MAP.get(meta.get("doc_type", "document"), KnowledgeSourceType.SOP)
            sim = max(0.0, 1.0 - float(v.get("distance", 1.0)))
            tit = meta.get("doc_title") or meta.get("section") or meta.get("source") or "Document"
            hits.append(
                KnowledgeHit(
                    source_type=doc_type,
                    source=str(meta.get("source", "")),
                    title=str(tit),
                    snippet=str(v.get("text", ""))[:400],
                    similarity=round(sim, 3),
                    resolved_solution=meta.get("resolved_solution"),
                    incident=str(meta.get("incident", "")),
                )
            )
        # retrieval is already scoped to the incident's own package, so every
        # hit is a real, relevant document; rank by similarity for display.
        hits.sort(key=lambda h: h.similarity, reverse=True)
        return hits

    def run(self, ctx: AnalysisResult) -> AnalysisResult:
        store = self._ensure_store()
        query = self.build_query(ctx)
        vectors = store.query(query, top_k=_QUERY_TOP_K, where={"incident": ctx.incident.number})
        ctx.knowledge = KnowledgeResult(query=query, hits=self._to_hits(vectors))
        logger.debug("RAG returned {} relevant hits for {}", len(ctx.knowledge.hits), ctx.incident.number)
        return ctx


class KnowledgeRagRunner(KnowledgeRagAgent):
    def __init__(self, store=None, emit=None):
        super().__init__(store=store)
        self._emit = emit

    def run(self, ctx: AnalysisResult) -> AnalysisResult:
        if self._emit:
            self._emit(self.name, EventStatus.RUNNING.value, "Querying knowledge base", ctx.incident.number)
        ctx = super().run(ctx)
        top = ctx.knowledge.top
        detail = f"top hit: {top.source_type.value} {top.source} @{top.similarity:.0%}" if top else "no hits"
        if self._emit:
            self._emit(self.name, EventStatus.COMPLETED.value, f"{len(ctx.knowledge.hits)} results", detail)
        return ctx