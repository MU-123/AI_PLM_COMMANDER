"""Reusable knowledge repository for agents and MCP tools."""

from __future__ import annotations

from plm_commander.rag.loader import build_chunks, build_index
from plm_commander.rag.vector_store import VectorStore


class KnowledgeService:
    """Searches and attributes the existing per-incident knowledge base."""

    def __init__(self, store: VectorStore | None = None) -> None:
        self._store = store

    def ensure_store(self) -> VectorStore:
        if self._store is None:
            self._store = VectorStore()
        if self._store.is_empty():
            build_index(self._store)
        return self._store

    def search(
        self,
        query: str,
        incident_number: str,
        top_k: int = 5,
        source_types: list[str] | None = None,
        metadata_filters: dict | None = None,
    ) -> list[dict]:
        where: dict = {
            "incident": incident_number,
            **(metadata_filters or {}),
        }
        where.pop("incident", None)
        where["incident"] = incident_number
        if source_types:
            where["doc_type"] = {"$in": source_types}
        vectors = self.ensure_store().query(query, top_k=top_k, where=where)
        return [
            {
                "text": vector["text"],
                "metadata": vector["metadata"],
                "similarity": round(max(0.0, 1.0 - float(vector["distance"])), 3),
            }
            for vector in vectors
        ]

    def retrieve_runbook(self, incident_number: str) -> list[dict]:
        return self.search(
            "runbook recovery steps root cause resolution",
            incident_number,
            top_k=20,
            source_types=["runbook"],
        )

    def search_historical_tickets(
        self,
        incident_number: str,
        query: str,
    ) -> list[dict]:
        return self.search(
            query or "similar historical incident resolution",
            incident_number,
            top_k=10,
            source_types=["historical_ticket"],
        )

    def search_sops(self, incident_number: str, query: str) -> list[dict]:
        return self.search(
            query or "standard operating procedure resolution",
            incident_number,
            top_k=10,
            source_types=["sop"],
        )

    def get_document_metadata(
        self,
        incident_number: str,
        source: str,
    ) -> list[dict]:
        matches = []
        for chunk in build_chunks():
            metadata = chunk["metadata"]
            if (
                metadata.get("incident") == incident_number
                and metadata.get("source") == source
            ):
                matches.append(metadata)
        return matches
