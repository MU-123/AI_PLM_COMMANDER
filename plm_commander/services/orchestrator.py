"""High-level orchestration facade.

Thin layer over the Commander agent used by the API, CLI and UI so they share
one entry point. Keeps the timeline event bus out of the agent internals.
"""

from __future__ import annotations

from plm_commander.agents.commander import Commander
from plm_commander.events import bus
from plm_commander.models import AnalysisResult, Incident
from plm_commander.servicenow.mock_service_now import MockServiceNow, get_service_now


class Orchestrator:
    """Coordinates the full PLM Commander workflow for an incident.

    Uses the module-level MockServiceNow singleton by default so every session,
    worker thread and entry point reads/writes ONE shared incident store - the
    single source of truth for the whole dashboard.
    """

    def __init__(self, service_now: MockServiceNow | None = None) -> None:
        self.commander = Commander(service_now=service_now or get_service_now())

    def analyze(self, incident_number: str) -> AnalysisResult:
        incident = self.commander.service_now.get_incident(incident_number)
        if not incident:
            raise KeyError(f"Incident {incident_number} not found")
        return self.commander.run_incident(incident)

    def timeline(self) -> list[dict]:
        return bus.snapshot()

    def incidents(self) -> list[Incident]:
        return self.commander.service_now.list_incidents()

    def get_incident(self, incident_number: str) -> Incident | None:
        return self.commander.service_now.get_incident(incident_number)


default_orchestrator = Orchestrator()