"""Deterministic mock PLM system-status provider."""

from __future__ import annotations

from plm_commander.models import Incident


class MockPLMStatusProvider:
    """Maps deterministic incident fixtures to mock system health."""

    def get_status(self, incident: Incident) -> dict:
        expected = (incident.expected_outcome or "Resolved").strip().lower()
        healthy = expected != "escalated"
        return {
            "incident_number": incident.number,
            "status": "Running" if healthy else "Degraded",
            "health_check": "PASS" if healthy else "FAIL",
            "expected_outcome": incident.expected_outcome,
            "mock": True,
        }
