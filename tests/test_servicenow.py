"""ServiceNow mock CRUD tests."""

from plm_commander.models import Incident, IncidentState, Severity
from plm_commander.servicenow.mock_service_now import MockServiceNow
from plm_commander.servicenow.seed import seed


def test_create_and_get(service_now):
    inc = Incident(number="INC999", title="t1", priority=Severity.P3)
    service_now.create_incident(inc)
    assert service_now.get_incident("INC999") is inc


def test_seed_creates_expected_incident(service_now):
    seed(service_now)
    inc = service_now.get_incident("INC0012345")
    assert inc is not None
    assert inc.title == "CATIA Check-in Failed"
    assert inc.priority == Severity.P1
    assert "Connection timeout while accessing ENOVIA" in inc.description


def test_update_and_delete(service_now):
    inc = Incident(number="INC100", title="x", priority=Severity.P4)
    service_now.create_incident(inc)
    inc.title = "y"
    service_now.update_incident(inc)
    assert service_now.get_incident("INC100").title == "y"
    assert service_now.delete_incident("INC100") is True
    assert service_now.get_incident("INC100") is None


def test_work_notes_and_ai_analysis(service_now):
    inc = Incident(number="INC200", title="x", priority=Severity.P3)
    service_now.create_incident(inc)
    service_now.add_work_note("INC200", "note1")
    service_now.set_ai_analysis("INC200", {"ai_confidence": 0.9})
    got = service_now.get_incident("INC200")
    assert len(got.work_notes) == 1
    assert got.ai_analysis["ai_confidence"] == 0.9


def test_state_transition_resolved(service_now):
    inc = Incident(number="INC300", title="x", priority=Severity.P3)
    service_now.create_incident(inc)
    service_now.set_state("INC300", IncidentState.RESOLVED)
    got = service_now.get_incident("INC300")
    assert got.state == IncidentState.RESOLVED
    assert got.resolved_at is not None


def test_missing_incident_returns_none(service_now):
    assert service_now.get_incident("INC-DOES-NOT-EXIST") is None