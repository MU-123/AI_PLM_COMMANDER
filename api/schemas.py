"""Pydantic models for the HTTP API layer.

Mostly thin views over the core domain models plus lightweight response
envelopes for lists and health checks.
"""

from __future__ import annotations

from datetime import datetime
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


class MCPServerHealth(BaseModel):
    name: str
    status: str
    tools: list[str]
    error: str = ""
    updated_at: datetime
    last_successful_connection: datetime | None = None


class MCPHealthResponse(BaseModel):
    enabled: bool
    servers: list[MCPServerHealth]


class MCPToolDefinitionResponse(BaseModel):
    server: str
    name: str
    description: str = ""
    input_schema: dict[str, Any]


class MCPToolsResponse(BaseModel):
    servers: dict[str, list[MCPToolDefinitionResponse]]


class AgentHistoryResponse(BaseModel):
    history: list[dict[str, Any]]


class RAGHistoryResponse(BaseModel):
    incident_number: str
    query: str
    insufficient_evidence: bool
    escalation_required: bool
    attempts: list[dict[str, Any]]
    validated_hits: list[dict[str, Any]]
    reasoning_context: dict[str, Any] | None


class ApprovalRequest(BaseModel):
    approved: bool
    engineer: str = ""
    reason: str = ""


class RemediationRequest(BaseModel):
    action: str
    approved: bool


class VerificationResponse(BaseModel):
    incident_number: str
    incident_state: str
    lifecycle_status: str
    verification: dict[str, Any]
    approval: dict[str, Any] | None
    remediation: dict[str, Any] | None