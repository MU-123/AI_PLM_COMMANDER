"""Pydantic models for the HTTP API layer.

Mostly thin views over the core domain models plus lightweight response
envelopes for lists and health checks.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: str
    version: str
    rag_chunks: int
    embedding_backend: str


class MessageResponse(BaseModel):
    message: str


class AnalyzeResponse(BaseModel):
    number: str
    duration_seconds: float
    result: dict[str, Any]