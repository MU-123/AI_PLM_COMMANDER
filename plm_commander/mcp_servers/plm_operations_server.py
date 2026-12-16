"""Local MCP server for mock PLM operations."""

from __future__ import annotations

import re
from typing import Any

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from plm_commander.agents.log_analysis import LogAnalysisAgent
from plm_commander.models import AnalysisResult
from plm_commander.servicenow.mock_service_now import get_service_now
from plm_commander.services.remediation import (
    MockRemediationError,
    MockRemediationExecutor,
)
from plm_commander.services.synthetic_data import SyntheticDataStore

mcp = MCPServer("PLM Commander Operations MCP")
_service_now = get_service_now()
_remediation = MockRemediationExecutor(_service_now)
_synthetic = SyntheticDataStore()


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
    """Derive system health from this incident's persisted synthetic metrics."""
    incident = _service_now.get_incident(incident_number)
    if incident is None:
        raise ToolError(f"Incident {incident_number} not found")
    diagnostics = _synthetic.monitoring_diagnostics(
        incident.model_dump(mode="json")
    )
    critical = [
        metric
        for metric in diagnostics["metrics"]
        if metric["status"] == "critical"
    ]
    return {
        "incident_number": incident_number,
        "status": "Degraded" if critical else "Running",
        "health_check": "FAIL" if critical else "PASS",
        "critical_metrics": critical,
        "monitoring_events": len(diagnostics["events"]),
        "mock": True,
    }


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
    """Create or retrieve the linked synthetic Jira issue."""
    incident = _service_now.get_incident(incident_number)
    if incident is None:
        raise ToolError(f"Incident {incident_number} not found")
    issue = _synthetic.create_jira_issue(
        incident.model_dump(mode="json"), summary
    )
    return {**issue, "mock": True}


@mcp.tool()
def send_mock_teams_notification(
    channel: str,
    message: str,
    incident_number: str = "",
) -> dict[str, Any]:
    """Persist an incident-linked synthetic Teams notification."""
    number = incident_number or next(
        iter(re.findall(r"INC\d+", message)), ""
    )
    incident = _service_now.get_incident(number) if number else None
    if incident is None:
        raise ToolError("A valid incident_number is required for Teams messages")
    channel_record = _synthetic.create_teams_channel(
        incident.model_dump(mode="json"), channel
    )
    sent = _synthetic.add_teams_message(
        incident.model_dump(mode="json"), "SupportPilot", message
    )
    return {**sent, "channel": channel_record["name"], "mock": True}


@mcp.tool()
def create_synthetic_jira_issue(
    incident_number: str,
    summary: str,
    description: str = "",
    priority: str = "",
) -> dict[str, Any]:
    """Create or retrieve a Jira issue linked to a synthetic incident."""
    incident = _service_now.get_incident(incident_number)
    if incident is None:
        raise ToolError(f"Incident {incident_number} not found")
    return _synthetic.create_jira_issue(
        incident.model_dump(mode="json"), summary, description, priority or None
    )


@mcp.tool()
def get_synthetic_jira_issue(issue_key: str) -> dict[str, Any]:
    """Retrieve a synthetic Jira issue by its SUP key."""
    issue = _synthetic.get_jira_issue(issue_key)
    if issue is None:
        raise ToolError(f"Jira issue {issue_key} not found")
    return issue


@mcp.tool()
def update_synthetic_jira_issue(
    issue_key: str,
    priority: str = "",
    status: str = "",
) -> dict[str, Any]:
    """Update a synthetic Jira issue priority and/or status."""
    if status and status not in {"Open", "In Progress", "Resolved", "Closed"}:
        raise ToolError(f"Invalid Jira status: {status}")
    if priority and priority not in {"P1", "P2", "P3", "P4"}:
        raise ToolError(f"Invalid Jira priority: {priority}")
    try:
        return _synthetic.update_jira_issue(
            issue_key, priority or None, status or None
        )
    except KeyError as exc:
        raise ToolError(str(exc)) from exc


@mcp.tool()
def add_synthetic_jira_comment(issue_key: str, comment: str) -> dict[str, Any]:
    """Add a persistent comment to a synthetic Jira issue."""
    try:
        return _synthetic.add_jira_comment(issue_key, comment)
    except KeyError as exc:
        raise ToolError(str(exc)) from exc


@mcp.tool()
def assign_synthetic_jira_issue(
    issue_key: str,
    engineer: str,
) -> dict[str, Any]:
    """Assign a synthetic Jira issue to a named synthetic engineer."""
    if engineer not in {"Mira Chen", "Alex Rivera", "Sam Patel"}:
        raise ToolError("Engineer must be Mira Chen, Alex Rivera, or Sam Patel")
    try:
        return _synthetic.assign_jira_issue(issue_key, engineer)
    except KeyError as exc:
        raise ToolError(str(exc)) from exc


@mcp.tool()
def get_synthetic_jira_history(issue_key: str) -> list[dict[str, Any]]:
    """Retrieve the persisted changes and comments for a Jira issue."""
    try:
        return _synthetic.jira_history(issue_key)
    except KeyError as exc:
        raise ToolError(str(exc)) from exc


@mcp.tool()
def create_synthetic_teams_channel(
    incident_number: str,
    name: str = "",
) -> dict[str, Any]:
    """Create or retrieve the incident's persistent synthetic Teams channel."""
    incident = _service_now.get_incident(incident_number)
    if incident is None:
        raise ToolError(f"Incident {incident_number} not found")
    return _synthetic.create_teams_channel(
        incident.model_dump(mode="json"), name or None
    )


def _incident_summary(incident: Any) -> str:
    analysis = incident.ai_analysis or {}
    root_cause = analysis.get("root_cause") or {}
    cause = (
        root_cause.get("cause", "")
        if isinstance(root_cause, dict)
        else str(root_cause)
    )
    recommendation = analysis.get("top_recommendation", "")
    return (
        f"Incident {incident.number} is {incident.state.value}. "
        f"Finding: {cause or incident.expected_root_cause or incident.title}. "
        f"Recommended action: {recommendation or 'diagnostics are in progress'}."
    )


@mcp.tool()
def send_synthetic_incident_notification(
    incident_number: str,
) -> dict[str, Any]:
    """Notify the incident's Teams channel using the stored incident analysis."""
    incident = _service_now.get_incident(incident_number)
    if incident is None:
        raise ToolError(f"Incident {incident_number} not found")
    return _synthetic.add_teams_message(
        incident.model_dump(mode="json"),
        "SupportPilot",
        _incident_summary(incident),
    )


@mcp.tool()
def generate_synthetic_escalation_notification(
    incident_number: str,
) -> dict[str, Any]:
    """Record a state-aware synthetic escalation notification."""
    incident = _service_now.get_incident(incident_number)
    if incident is None:
        raise ToolError(f"Incident {incident_number} not found")
    if incident.state.value not in {"Pending Escalation", "Escalated"}:
        raise ToolError(
            f"Incident {incident_number} is not in an escalated state"
        )
    reason = incident.escalation_reason or incident.expected_outcome
    return _synthetic.add_teams_message(
        incident.model_dump(mode="json"),
        "SupportPilot Escalation",
        f"Escalation for {incident.number}: {reason}. "
        f"Assigned team: {incident.escalation_team or incident.assignment_group}.",
    )


@mcp.tool()
def simulate_synthetic_engineer_response(
    incident_number: str,
    engineer: str = "Mira Chen",
) -> dict[str, Any]:
    """Record a deterministic synthetic engineer acknowledgement."""
    if engineer not in {"Mira Chen", "Alex Rivera", "Sam Patel"}:
        raise ToolError("Engineer must be Mira Chen, Alex Rivera, or Sam Patel")
    incident = _service_now.get_incident(incident_number)
    if incident is None:
        raise ToolError(f"Incident {incident_number} not found")
    analysis = incident.ai_analysis or {}
    root_cause = analysis.get("root_cause") or {}
    cause = (
        root_cause.get("cause", "")
        if isinstance(root_cause, dict)
        else str(root_cause)
    )
    if analysis:
        message = (
            f"Acknowledged {incident.number} ({incident.state.value}). "
            f"Reviewed the recorded finding: {cause or incident.title}. "
            f"Current recommendation: "
            f"{analysis.get('top_recommendation') or 'continue with the recorded workflow'}."
        )
    else:
        message = (
            f"Acknowledged {incident.number} ({incident.state.value}). "
            "SupportPilot analysis is not yet recorded; I will wait for the "
            "incident diagnostics before recommending a resolution path."
        )
    return _synthetic.add_teams_message(
        incident.model_dump(mode="json"),
        engineer,
        message,
    )


@mcp.tool()
def get_synthetic_teams_messages(
    incident_number: str,
) -> list[dict[str, Any]]:
    """Retrieve persisted synthetic Teams messages for an incident."""
    if _service_now.get_incident(incident_number) is None:
        raise ToolError(f"Incident {incident_number} not found")
    return _synthetic.teams_messages(incident_number)


@mcp.tool()
def get_monitoring_diagnostics(incident_number: str) -> dict[str, Any]:
    """Retrieve deterministic CPU, memory, service, and error monitoring evidence."""
    incident = _service_now.get_incident(incident_number)
    if incident is None:
        raise ToolError(f"Incident {incident_number} not found")
    return _synthetic.monitoring_diagnostics(incident.model_dump(mode="json"))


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
