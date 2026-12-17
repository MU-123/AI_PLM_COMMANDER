"""End-to-end orchestrator + ServiceNow patch-back tests."""

import pytest

from plm_commander.agents.commander import Commander
from plm_commander.config import settings
from plm_commander.mcp.manager import MCPManager
from plm_commander.models import IncidentState
from plm_commander.rag.embedder import RealEmbeddingProvider
from plm_commander.rag.vector_store import VectorStore
from plm_commander.services.orchestrator import Orchestrator


def test_orchestrator_uses_configured_mcp_by_default(monkeypatch):
    monkeypatch.setattr(settings, "mcp_enabled", True)

    orch = Orchestrator()

    assert orch.commander.mcp_enabled is True
    assert isinstance(orch.commander._mcp_manager, MCPManager)


def test_orchestrator_custom_service_now_remains_direct(
    monkeypatch,
    seeded_service_now,
):
    monkeypatch.setattr(settings, "mcp_enabled", True)

    orch = Orchestrator(service_now=seeded_service_now)

    assert orch.commander.mcp_enabled is False


def test_full_pipeline_patches_servicenow(seeded_service_now, vector_store):
    commander = Commander(
        service_now=seeded_service_now,
        store=vector_store,
        build_rag_index=False,
    )
    inc = seeded_service_now.get_incident("INC0012345")
    result = commander.run_incident(inc)

    # cascade assertions
    assert result.incident_analysis["affected_applications"]
    assert result.root_cause is not None
    assert result.resolution.recommendations
    assert result.automation.steps
    assert result.report is not None
    assert result.timeline

    # ServiceNow patch-back
    updated = seeded_service_now.get_incident("INC0012345")
    assert updated.ai_analysis is not None
    assert updated.ai_analysis["root_cause"]["confidence"] > 0
    assert len(updated.work_notes) >= 1
    # INC0012345 is a Resolved-outcome incident -> closed out as resolved
    assert updated.state == IncidentState.RESOLVED
    assert updated.resolved_at is not None
    assert updated.ai_analysis["verification"]["is_resolved"] is True


def test_real_rag_completes_incident_analysis(
    seeded_service_now,
    tmp_dir,
):
    store = VectorStore(
        persist_path=tmp_dir / "real-chroma",
        embedder=RealEmbeddingProvider(),
    )
    store.build_index(
        [
            {
                "text": (
                    "INC0012345 CATIA check-in fails when the ENOVIA connector "
                    "times out. Restart the ENOVIA Connector service, verify "
                    "connectivity, and retry the check-in."
                ),
                "metadata": {
                    "incident": "INC0012345",
                    "doc_type": "runbook",
                    "source": "runbook.md",
                    "section": "ENOVIA connector timeout",
                    "doc_title": "CATIA check-in recovery",
                },
            }
        ]
    )
    incident = seeded_service_now.get_incident("INC0012345")

    result = Commander(
        service_now=seeded_service_now,
        store=store,
        build_rag_index=False,
    ).run_incident(incident)

    assert result.knowledge.hits
    assert result.knowledge.hits[0].source == "runbook.md"
    assert result.root_cause is not None
    assert result.resolution.recommendations
    assert result.report is not None


def test_escalated_incident_patches_servicenow(seeded_service_now, vector_store):
    commander = Commander(
        service_now=seeded_service_now,
        store=vector_store,
        build_rag_index=False,
    )
    inc = seeded_service_now.get_incident("INC0012348")
    result = commander.run_incident(inc)

    assert result.verification is not None
    assert result.verification.is_resolved is False
    assert result.escalation is not None
    assert result.escalation.recommended_team == "Network Team"
    assert result.report is not None
    assert result.report.resolved is False
    assert "Escalation" in result.report.to_markdown()
    assert "Recommended Team" in result.report.to_markdown()

    updated = seeded_service_now.get_incident("INC0012348")
    assert updated.state == IncidentState.PENDING_ESCALATION
    assert updated.resolved_at is None
    assert updated.ai_analysis["escalation"]["recommended_team"] == "Network Team"


def test_pipeline_via_orchestrator(seeded_service_now, vector_store):
    orch = Orchestrator(service_now=seeded_service_now)
    orch.commander = Commander(
        service_now=seeded_service_now,
        store=vector_store,
        build_rag_index=False,
    )
    result = orch.analyze("INC0012345")
    assert result.report.incident_number == "INC0012345"
    assert orch.timeline()


def test_unknown_incident_raises(seeded_service_now, vector_store):
    orch = Orchestrator(service_now=seeded_service_now)
    orch.commander = Commander(
        service_now=seeded_service_now,
        store=vector_store,
        build_rag_index=False,
    )
    with pytest.raises(KeyError):
        orch.analyze("INC9999999")