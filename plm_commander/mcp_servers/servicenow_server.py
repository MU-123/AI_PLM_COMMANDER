"""Local MCP server for the mock ServiceNow backend."""

from __future__ import annotations

from typing import Any

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from plm_commander.models import ApprovalDecision, Incident
from plm_commander.servicenow.mock_service_now import get_service_now

mcp = MCPServer("PLM Commander ServiceNow MCP")
_service_now = get_service_now()


@mcp.tool()
def get_incident(number: str) -> dict[str, Any]:
    """Get one incident from the mock ServiceNow backend."""
    incident = _service_now.get_incident(number)
    if incident is None:
        raise ToolError(f"Incident {number} not found")
    return incident.model_dump(mode="json")


@mcp.tool()
def list_incidents() -> list[dict[str, Any]]:
    """List all incidents from the mock ServiceNow backend."""
    return [incident.model_dump(mode="json") for incident in _service_now.list_incidents()]


@mcp.tool()
def create_incident(incident: dict[str, Any]) -> dict[str, Any]:
    """Create one persistent synthetic ServiceNow incident."""
    try:
        model = Incident.model_validate(incident)
    except ValueError as exc:
        raise ToolError(f"Invalid incident payload: {exc}") from exc
    return _service_now.create_incident(model).model_dump(mode="json")


@mcp.tool()
def update_incident(incident: dict[str, Any]) -> dict[str, Any]:
    """Update an incident using the shared Pydantic domain model."""
    try:
        model = Incident.model_validate(incident)
    except ValueError as exc:
        raise ToolError(f"Invalid incident payload: {exc}") from exc
    return _service_now.update_incident(model).model_dump(mode="json")


@mcp.tool()
def add_work_notes(number: str, text: str) -> dict[str, Any]:
    """Append a work note to an incident."""
    try:
        return _service_now.add_work_note(number, text).model_dump(mode="json")
    except KeyError as exc:
        raise ToolError(str(exc)) from exc


@mcp.tool()
def assign_incident(
    number: str,
    assignment_group: str,
    assigned_to: str,
) -> dict[str, Any]:
    """Assign an incident to a group and engineer."""
    try:
        return _service_now.assign_incident(
            number,
            assignment_group,
            assigned_to,
        ).model_dump(mode="json")
    except KeyError as exc:
        raise ToolError(str(exc)) from exc


@mcp.tool()
def update_incident_state(number: str, state: str) -> dict[str, Any]:
    """Update an incident state using the existing state transition method."""
    try:
        return _service_now.set_state(number, state).model_dump(mode="json")
    except (KeyError, ValueError) as exc:
        raise ToolError(str(exc)) from exc


@mcp.tool()
def get_incident_history(number: str) -> list[dict[str, Any]]:
    """Retrieve persisted state, assignment, approval, and work-note history."""
    incident = _service_now.get_incident(number)
    if incident is None:
        raise ToolError(f"Incident {number} not found")
    history = list(incident.extended.get("history", []))
    for note in incident.work_notes:
        if not any(
            item.get("action") == "work_note"
            and item.get("details") == note.get("text", "")
            for item in history
        ):
            history.append(
                {
                    "action": "work_note",
                    "details": note.get("text", ""),
                    "timestamp": note.get("ts", ""),
                }
            )
    return sorted(history, key=lambda item: item.get("timestamp", ""))


@mcp.tool()
def submit_approval(
    number: str,
    approved: bool,
    selected_action: str,
    engineer: str = "",
    reason: str = "",
) -> dict[str, Any]:
    """Persist an explicit engineer approval or rejection."""
    decision = ApprovalDecision(
        status="approved" if approved else "rejected",
        selected_action=selected_action,
        engineer=engineer,
        reason=reason,
    )
    try:
        return _service_now.set_approval_decision(number, decision).model_dump(
            mode="json"
        )
    except KeyError as exc:
        raise ToolError(str(exc)) from exc


if __name__ == "__main__":
    mcp.run()
