"""High-level orchestration facade.

Thin layer over the Commander agent used by the API, CLI and UI so they share
one entry point. Keeps the timeline event bus out of the agent internals.
"""

from __future__ import annotations

from plm_commander.agents.commander import Commander
from plm_commander.config import settings
from plm_commander.events import bus
from plm_commander.models import AnalysisResult, Incident
from plm_commander.servicenow.mock_service_now import MockServiceNow, get_service_now
from plm_commander.services.analytics import save_run_result


class Orchestrator:
    """Coordinates the full PLM Commander workflow for an incident.

    Uses the module-level MockServiceNow singleton by default so every session,
    worker thread and entry point reads/writes ONE shared incident store - the
    single source of truth for the whole dashboard.
    """

    def __init__(
        self,
        service_now: MockServiceNow | None = None,
        mcp_enabled: bool | None = None,
        persist_history: bool | None = None,
    ) -> None:
        if persist_history is None:
            persist_history = service_now is None
        if mcp_enabled is None:
            mcp_enabled = settings.mcp_enabled and service_now is None
        self.persist_history = persist_history
        self.commander = Commander(
            service_now=service_now or get_service_now(),
            mcp_enabled=mcp_enabled,
        )
        self._analysis_history: dict[str, AnalysisResult] = {}

    def analyze(self, incident_number: str) -> AnalysisResult:
        incident = self.commander.service_now.get_incident(incident_number)
        if not incident:
            raise KeyError(f"Incident {incident_number} not found")
        result = self.commander.run_incident(incident)
        self._analysis_history[incident_number] = result
        if self.persist_history:
            save_run_result(result)
        return result

    def timeline(self) -> list[dict]:
        return bus.snapshot()

    def incidents(self) -> list[Incident]:
        return self.commander.service_now.list_incidents()

    def get_incident(self, incident_number: str) -> Incident | None:
        return self.commander.service_now.get_incident(incident_number)

    def submit_approval(
        self,
        incident_number: str,
        approved: bool,
        engineer: str = "",
        reason: str = "",
    ) -> AnalysisResult:
        """Resume a paused MCP workflow after explicit approval."""
        result = self.commander.resume_incident(
            incident_number,
            approved=approved,
            engineer=engineer,
            reason=reason,
        )
        self._analysis_history[incident_number] = result
        if self.persist_history:
            save_run_result(result)
        return result

    def agent_history(self, incident_number: str | None = None) -> list[dict]:
        """Return stored agent execution history and timeline."""
        results = (
            [self._analysis_history[incident_number]]
            if incident_number and incident_number in self._analysis_history
            else list(self._analysis_history.values())
        )
        return [
            {
                "incident_number": result.incident.number,
                "agent_state": result.agent_state.value,
                "approval_status": result.approval_status,
                "execution_history": [
                    record.model_dump(mode="json")
                    for record in result.execution_history
                ],
                "timeline": result.timeline,
                "duration_seconds": result.duration_seconds,
            }
            for result in results
        ]

    def rag_history(self, incident_number: str) -> dict:
        """Return Agentic RAG attempts for one stored analysis."""
        result = self._analysis_history.get(incident_number)
        if result is None:
            raise KeyError(f"No analysis history for incident {incident_number}")
        return {
            "incident_number": incident_number,
            "query": result.knowledge.query,
            "insufficient_evidence": result.knowledge.insufficient_evidence,
            "escalation_required": result.knowledge.escalation_required,
            "attempts": [
                attempt.model_dump(mode="json")
                for attempt in result.knowledge.attempts
            ],
            "validated_hits": [
                hit.model_dump(mode="json")
                for hit in result.knowledge.hits
            ],
            "reasoning_context": (
                result.knowledge.reasoning_context.model_dump(mode="json")
                if result.knowledge.reasoning_context
                else None
            ),
        }


default_orchestrator = Orchestrator(mcp_enabled=False)