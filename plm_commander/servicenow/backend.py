"""ServiceNow backend interface and in-memory/JSON mock.

The protocol defines the contract the rest of the application depends on.
Swapping in a real ServiceNow REST client later only requires a new
implementation of this interface - no agent code changes.
"""

from __future__ import annotations

from typing import Protocol

from plm_commander.models import Incident


class ServiceNowBackend(Protocol):
    """Contract for ServiceNow integrations."""

    def get_incident(self, number: str) -> Incident | None: ...

    def create_incident(self, incident: Incident) -> Incident: ...

    def update_incident(self, incident: Incident) -> Incident: ...

    def delete_incident(self, number: str) -> bool: ...

    def list_incidents(self) -> list[Incident]: ...

    def add_work_note(self, number: str, text: str) -> Incident: ...

    def assign_incident(
        self,
        number: str,
        assignment_group: str,
        assigned_to: str,
    ) -> Incident: ...

    def set_approval_decision(
        self,
        number: str,
        decision: Any,
    ) -> Incident: ...

    def set_remediation_result(
        self,
        number: str,
        result: Any,
    ) -> Incident: ...

    def set_ai_analysis(self, number: str, analysis: dict) -> Incident: ...

    def set_state(self, number: str, state: str) -> Incident: ...