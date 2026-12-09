"""Local MCP server for per-incident knowledge retrieval."""

from __future__ import annotations

from typing import Any

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from plm_commander.rag.knowledge_service import KnowledgeService

mcp = MCPServer("PLM Commander Knowledge MCP")
_knowledge = KnowledgeService()
_ALLOWED_SOURCE_TYPES = {
    "runbook",
    "sop",
    "historical_ticket",
    "teams_history",
    "engineer_notes",
}


def _validate_source_types(source_types: list[str] | None) -> list[str] | None:
    if source_types is None:
        return None
    invalid = set(source_types) - _ALLOWED_SOURCE_TYPES
    if invalid:
        raise ToolError(f"Invalid knowledge source types: {sorted(invalid)}")
    return source_types


@mcp.tool()
def search_knowledge(
    query: str,
    incident_number: str,
    top_k: int = 5,
    source_types: list[str] | None = None,
    metadata_filters: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Search the existing ChromaDB knowledge index."""
    if top_k < 1 or top_k > 100:
        raise ToolError("top_k must be between 1 and 100")
    return _knowledge.search(
        query,
        incident_number,
        top_k=top_k,
        source_types=_validate_source_types(source_types),
        metadata_filters=metadata_filters,
    )


@mcp.tool()
def retrieve_runbook(incident_number: str) -> list[dict[str, Any]]:
    """Retrieve runbook chunks for one incident."""
    return _knowledge.retrieve_runbook(incident_number)


@mcp.tool()
def search_historical_tickets(
    incident_number: str,
    query: str = "",
) -> list[dict[str, Any]]:
    """Search historical tickets in one incident package."""
    return _knowledge.search_historical_tickets(incident_number, query)


@mcp.tool()
def search_sops(
    incident_number: str,
    query: str = "",
) -> list[dict[str, Any]]:
    """Search SOPs in one incident package."""
    return _knowledge.search_sops(incident_number, query)


@mcp.tool()
def get_document_metadata(
    incident_number: str,
    source: str,
) -> list[dict[str, Any]]:
    """Get source metadata for an incident-specific document."""
    return _knowledge.get_document_metadata(incident_number, source)


if __name__ == "__main__":
    mcp.run()
