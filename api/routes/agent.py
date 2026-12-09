"""Agent execution and RAG history endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from api.schemas import AgentHistoryResponse, RAGHistoryResponse
from plm_commander.services.orchestrator import default_orchestrator

router = APIRouter(prefix="/api", tags=["agent"])


@router.get("/agent/history", response_model=AgentHistoryResponse)
def agent_history():
    return {"history": default_orchestrator.agent_history()}


@router.get(
    "/incidents/{number}/agent/history",
    response_model=AgentHistoryResponse,
)
def incident_agent_history(number: str):
    history = default_orchestrator.agent_history(number)
    if not history:
        raise HTTPException(
            status_code=404,
            detail=f"No agent history for incident {number}",
        )
    return {"history": history}


@router.get(
    "/incidents/{number}/rag/history",
    response_model=RAGHistoryResponse,
)
def rag_history(number: str):
    try:
        return default_orchestrator.rag_history(number)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
