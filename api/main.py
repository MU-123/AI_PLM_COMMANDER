"""FastAPI application factory for PLM Commander.

Exposes the mock ServiceNow incident CRUD, the analysis workflow, the live
timeline, RCA downloads and dashboard analytics. Run with:

    uvicorn api.main:app --reload
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.routes import agent, approval, analyze, incidents, mcp, rca
from api.schemas import HealthResponse
from plm_commander import __version__
from plm_commander.config import settings
from plm_commander.rag.loader import build_index
from plm_commander.rag.vector_store import VectorStore
from plm_commander.servicenow.seed import seed

_rag_chunks = 0


def create_app() -> FastAPI:
    global _rag_chunks
    app = FastAPI(
        title="PLM Commander",
        version=__version__,
        description="AI Copilot for the PLM Support Team (mock integrations).",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Ensure seed data + knowledge index are ready on startup.
    seed()
    store = VectorStore()
    if store.is_empty():
        _rag_chunks = build_index(store)[1]
    else:
        _rag_chunks = store.count()

    app.include_router(incidents.router)
    app.include_router(analyze.router)
    app.include_router(rca.router)
    app.include_router(mcp.router)
    app.include_router(agent.router)
    app.include_router(approval.router)

    @app.get("/", include_in_schema=False)
    def root():
        return {"status": "ok", "app": "PLM Commander", "version": __version__}

    @app.get("/api/health", response_model=HealthResponse, tags=["system"])
    def health():
        return HealthResponse(
            status="ok",
            version=__version__,
            rag_chunks=_rag_chunks,
            embedding_backend=settings.embedding_backend,
        )

    return app


app = create_app()