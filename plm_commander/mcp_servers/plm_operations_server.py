"""Local MCP server for mock PLM operations."""

from __future__ import annotations

from typing import Any

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from plm_commander.agents.log_analysis import LogAnalysisAgent
from plm_commander.integrations.mocks import MockJira, MockTeams
from plm_commander.models import AnalysisResult
from plm_commander.servicenow.mock_service_now import get_service_now
from plm_commander.services.plm_status import MockPLMStatusProvider
from plm_commander.services.remediation import (
    MockRemediationError,
    MockRemediationExecutor,
)

mcp = MCPServer("PLM Commander Operations MCP")
_service_now = get_service_now()
_status = MockPLMStatusProvider()
_remediation = MockRemediationExecutor(_service_now)


@mcp.tool()
def analyze_application_logs(incident_number: str) -> dict[str, Any]:
    """Analyze the incident-specific application log."""
    incident = _service_now.get_incident(incident_number)
    if incident is None:
        raise ToolError(f"Incident {incident_number} not found")
    ctx = AnalysisResult(incident=incident)
    LogAnalysisAgent().run(ctx)
    return ctx.log_analysis.model_dump(mode="json")


@mcp.tool()
def get_plm_system_status(incident_number: str) -> dict[str, Any]:
    """Get deterministic mock PLM system status."""
    incident = _service_now.get_incident(incident_number)
    if incident is None:
        raise ToolError(f"Incident {incident_number} not found")
    return _status.get_status(incident)


@mcp.tool()
def search_related_incidents(
    query: str,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Search the mock incident queue by incident text."""
    if limit < 1 or limit > 100:
        raise ToolError("limit must be between 1 and 100")
    terms = query.lower().split()
    matches = []
    for incident in _service_now.list_incidents():
        blob = " ".join(
            (
                incident.number,
                incident.title,
                incident.category,
                incident.subcategory,
                incident.short_description,
                incident.description,
            )
        ).lower()
        if not terms or all(term in blob for term in terms):
            matches.append(incident.model_dump(mode="json"))
            if len(matches) >= limit:
                break
    return matches


@mcp.tool()
def create_mock_jira_ticket(
    incident_number: str,
    summary: str,
) -> dict[str, Any]:
    """Create a mock Jira ticket in the existing JSON-backed integration."""
    key = MockJira().create_incident_task(incident_number, summary)
    return {"key": key, "incident_number": incident_number, "mock": True}


@mcp.tool()
def send_mock_teams_notification(
    channel: str,
    message: str,
) -> dict[str, Any]:
    """Send a mock Teams notification in the existing JSON-backed integration."""
    status = MockTeams().post_to_channel(channel, message)
    return {"channel": channel, "status": status, "mock": True}


@mcp.tool()
def execute_mock_remediation(
    incident_number: str,
    action: str,
    approved: bool,
) -> dict[str, Any]:
    """Execute an allowlisted mock remediation only with explicit approval."""
    try:
        return _remediation.execute(incident_number, action, approved)
    except MockRemediationError as exc:
        raise ToolError(str(exc)) from exc


if __name__ == "__main__":
    mcp.run()
