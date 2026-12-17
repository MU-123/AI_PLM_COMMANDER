"""Complete Agentic AI incident-resolution end-to-end test."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from mcp import StdioServerParameters

from plm_commander.agents.commander import Commander
from plm_commander.config import settings
from plm_commander.mcp.manager import MCPManager
from plm_commander.mcp.stdio import SERVER_MODULES
from plm_commander.models import AgentExecutionState, Incident, IncidentState
from plm_commander.servicenow.mock_service_now import MockServiceNow
from plm_commander.services.orchestrator import Orchestrator
from plm_commander.services.synthetic_data import SyntheticDataStore


def _manager(tmp_path: Path) -> MCPManager:
    parameters = {}
    for name, module in SERVER_MODULES.items():
        parameters[name] = StdioServerParameters(
            command=sys.executable,
            args=["-m", module],
            cwd=settings.project_dir,
            env={
                "PYTHONPATH": str(settings.project_dir),
                "PLM_INCIDENT_DIR": str(tmp_path),
                "PLM_DATA_DIR": str(tmp_path),
                "PLM_CHROMA_PATH": str(tmp_path / "chroma"),
                "PLM_SYNTHETIC_DB_PATH": str(tmp_path / "synthetic.sqlite3"),
                "PLM_EMBEDDING_BACKEND": "fallback",
                "PLM_REASONING_BACKEND": "mock",
            },
        )
    return MCPManager(
        server_parameters=parameters,
        timeout_seconds=15,
        retry_attempts=0,
        history_store=SyntheticDataStore(tmp_path / "synthetic.sqlite3"),
    )


def test_complete_agentic_incident_resolution(tmp_path, monkeypatch):
    class FakeEmail:
        def send(self, to, subject, body):
            return "sent"

    monkeypatch.setattr(
        "plm_commander.agents.commander.MockEmail",
        FakeEmail,
    )
    service_now = MockServiceNow(data_dir=tmp_path)
    payload = json.loads(
        (settings.incident_dir / "INC0012345.json").read_text(encoding="utf-8")
    )
    (tmp_path / "INC0012345.json").write_text(
        json.dumps(payload),
        encoding="utf-8",
    )
    incident = Incident.model_validate(payload)
    service_now.create_incident(incident)

    orchestrator = Orchestrator(service_now=service_now)
    orchestrator.commander = Commander(
        service_now=service_now,
        mcp_manager=_manager(tmp_path),
        mcp_enabled=True,
        approval_required=True,
        build_rag_index=False,
    )

    pending = orchestrator.analyze("INC0012345")

    assert pending.agent_state == AgentExecutionState.AWAITING_APPROVAL
    assert pending.approval_status == "awaiting_engineer_approval"
    assert pending.knowledge.attempts
    assert pending.root_cause is not None
    assert pending.resolution.recommendations
    assert pending.report is None

    completed = orchestrator.submit_approval(
        "INC0012345",
        approved=True,
        engineer="L2 Engineer",
        reason="Approved after evidence review.",
    )

    assert completed.agent_state == AgentExecutionState.COMPLETED
    assert completed.approval is not None
    assert completed.approval.status.value == "approved"
    assert completed.remediation is not None
    assert completed.remediation.status == "completed"
    assert completed.verification is not None
    assert completed.verification.is_resolved is True
    assert completed.report is not None
    assert completed.report.resolved is True

    synced = service_now.get_incident("INC0012345")
    assert synced is not None
    assert synced.state == IncidentState.RESOLVED
    assert synced.approval is not None
    assert synced.remediation is not None
    assert synced.ai_analysis is not None
    assert synced.ai_analysis["verification"]["is_resolved"] is True
    assert synced.ai_analysis["remediation"]["status"] == "completed"

    history = orchestrator.agent_history("INC0012345")
    assert history
    assert history[0]["incident_number"] == "INC0012345"
    assert history[0]["execution_history"]

    rag_history = orchestrator.rag_history("INC0012345")
    assert rag_history["attempts"]
    assert rag_history["validated_hits"]
