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
    KnowledgeSourceType,
)
from plm_commander.rag.agentic import (
    DeterministicQueryPlanner,
    DeterministicRetrievalEvaluator,
    execute_agentic_rag_async,
    execute_agentic_rag,
    QueryPlanner,
    RetrievalEvaluator,
)
from plm_commander.rag.loader import build_index
from plm_commander.rag.vector_store import VectorStore
from plm_commander.reasoning import ReasoningProvider, build_reasoning_provider

_DOC_TYPE_MAP = {
    "runbook": KnowledgeSourceType.RUNBOOK,
    "sop": KnowledgeSourceType.SOP,
    "historical_ticket": KnowledgeSourceType.HISTORICAL_TICKET,
    "teams_history": KnowledgeSourceType.TEAMS_HISTORY,
    "engineer_notes": KnowledgeSourceType.ENGINEER_NOTES,
}

class KnowledgeRagAgent(Agent):
    name = "Knowledge RAG"

    def __init__(
        self,
        store: VectorStore | None = None,
        planner: QueryPlanner | None = None,
        evaluator: RetrievalEvaluator | None = None,
        reasoning: ReasoningProvider | None = None,
    ) -> None:
        # If no store passed, use the persistent default and lazily ensure
        # the index exists.
        self._store = store
        self._owned_store = store is None
        self._initialized = store is not None
        self._planner = planner or DeterministicQueryPlanner()
        self._evaluator = evaluator or DeterministicRetrievalEvaluator()
        self._reasoning = reasoning or build_reasoning_provider()

    def _ensure_store(self) -> VectorStore:
        if self._store is None:
            self._store = VectorStore()
        if not self._initialized:
            if self._store.is_empty():
                build_index(self._store)
            self._initialized = True
        return self._store

    def build_query(self, ctx: AnalysisResult) -> str:
        return self._planner.plan(ctx).query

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
                    metadata=meta,
                )
            )
        # retrieval is already scoped to the incident's own package, so every
        # hit is a real, relevant document; rank by similarity for display.
        hits.sort(key=lambda h: h.similarity, reverse=True)
        return hits

    def run(self, ctx: AnalysisResult) -> AnalysisResult:
        store = self._ensure_store()
        ctx.knowledge = execute_agentic_rag(
            ctx,
            retrieve=store.query,
            to_hits=self._to_hits,
            planner=self._planner,
            evaluator=self._evaluator,
            reasoning=self._reasoning,
        )
        logger.debug(
            "Agentic RAG returned {} validated hits in {} attempt(s) for {}",
            len(ctx.knowledge.hits),
            len(ctx.knowledge.attempts),
            ctx.incident.number,
        )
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
        detail = (
            f"top hit: {top.source_type.value} {top.source} @{top.similarity:.0%}"
            if top
            else "no validated evidence"
        )
        if self._emit:
            self._emit(
                self.name,
                EventStatus.COMPLETED.value,
                f"{len(ctx.knowledge.hits)} validated results in "
                f"{len(ctx.knowledge.attempts)} attempt(s)",
                detail,
            )
        return ctx


class MCPKnowledgeRagAgent(Agent):
    """Agentic RAG agent that retrieves evidence through the Knowledge MCP."""

    name = "Knowledge RAG"

    def __init__(
        self,
        manager,
        planner: QueryPlanner | None = None,
        evaluator: RetrievalEvaluator | None = None,
        reasoning: ReasoningProvider | None = None,
    ) -> None:
        self._manager = manager
        self._planner = planner or DeterministicQueryPlanner()
        self._evaluator = evaluator or DeterministicRetrievalEvaluator()
        self._reasoning = reasoning or build_reasoning_provider()

    def run(self, ctx: AnalysisResult) -> AnalysisResult:
        raise RuntimeError("MCPKnowledgeRagAgent.run_async() is required")

    async def run_async(self, ctx: AnalysisResult) -> AnalysisResult:
        async def retrieve(query: str, top_k: int, where: dict) -> list[dict]:
            source_types = []
            doc_type = where.get("doc_type")
            if isinstance(doc_type, dict):
                source_types = doc_type.get("$in", [])
            metadata_filters = {
                key: value
                for key, value in where.items()
                if key not in {"incident", "doc_type"}
            }
            return await self._manager.invoke(
                "knowledge",
                "search_knowledge",
                {
                    "query": query,
                    "incident_number": ctx.incident.number,
                    "top_k": top_k,
                    "source_types": source_types,
                    "metadata_filters": metadata_filters,
                },
                agent="Knowledge RAG Agent",
            )

        ctx.knowledge = await execute_agentic_rag_async(
            ctx,
            retrieve=retrieve,
            to_hits=self._to_mcp_hits,
            planner=self._planner,
            evaluator=self._evaluator,
            reasoning=self._reasoning,
        )
        return ctx

    @staticmethod
    def _to_mcp_hits(payloads: list[dict]) -> list[KnowledgeHit]:
        hits: list[KnowledgeHit] = []
        for payload in payloads:
            metadata = payload.get("metadata", {})
            doc_type = _DOC_TYPE_MAP.get(
                metadata.get("doc_type", "document"),
                KnowledgeSourceType.SOP,
            )
            hits.append(
                KnowledgeHit(
                    source_type=doc_type,
                    source=str(metadata.get("source", "")),
                    title=str(
                        metadata.get("doc_title")
                        or metadata.get("section")
                        or metadata.get("source")
                        or "Document"
                    ),
                    snippet=str(payload.get("text", ""))[:400],
                    similarity=round(float(payload.get("similarity", 0.0)), 3),
                    resolved_solution=metadata.get("resolved_solution"),
                    incident=str(metadata.get("incident", "")),
                    metadata=metadata,
                )
            )
        hits.sort(key=lambda hit: hit.similarity, reverse=True)
        return hits