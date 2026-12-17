"""MCP-backed Commander orchestration tests."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from mcp import StdioServerParameters

from plm_commander.agents.commander import Commander
from plm_commander.config import settings
from plm_commander.mcp.manager import MCPManager
from plm_commander.mcp.stdio import SERVER_MODULES
from plm_commander.models import (
    AgentExecutionState,
    ApprovalStatus,
    Incident,
    IncidentState,
)
from plm_commander.servicenow.mock_service_now import MockServiceNow
from plm_commander.services.synthetic_data import SyntheticDataStore


def _manager(tmp_path: Path) -> MCPManager:
    synthetic_db = tmp_path / "synthetic.sqlite3"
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
                "PLM_SYNTHETIC_DB_PATH": str(synthetic_db),
                "PLM_EMBEDDING_BACKEND": "fallback",
                "PLM_REASONING_BACKEND": "mock",
            },
        )
    return MCPManager(
        server_parameters=parameters,
        timeout_seconds=15,
        retry_attempts=0,
        history_store=SyntheticDataStore(synthetic_db),
    )


def _seed_incident(service_now: MockServiceNow, number: str, tmp_path: Path) -> Incident:
    source = settings.incident_dir / f"{number}.json"
    payload = json.loads(source.read_text(encoding="utf-8"))
    (tmp_path / f"{number}.json").write_text(
        json.dumps(payload),
        encoding="utf-8",
    )
    incident = Incident.model_validate(payload)
    service_now.create_incident(incident)
    return incident


def test_mcp_commander_resolves_and_synchronizes(tmp_path, monkeypatch):
    class FakeEmail:
        def send(self, to, subject, body):
            return "sent"

    monkeypatch.setattr(
        "plm_commander.agents.commander.MockEmail",
        FakeEmail,
    )
    service_now = MockServiceNow(data_dir=tmp_path)
    incident = _seed_incident(service_now, "INC0012345", tmp_path)
    commander = Commander(
        service_now=service_now,
        mcp_manager=_manager(tmp_path),
        mcp_enabled=True,
        approval_required=False,
        build_rag_index=False,
    )

    result = commander.run_incident(incident)

    assert result.agent_state == AgentExecutionState.COMPLETED
    assert result.report is not None
    assert result.report.resolved is True
    assert result.knowledge.attempts
    assert result.knowledge.attempts[0].relevant_hits >= 1
    assert result.mcp_statuses
    assert all(status.status == "connected" for status in result.mcp_statuses)
    assert result.mcp_history
    assert any(invocation.tool == "get_incident" for invocation in result.mcp_history)
    assert any(invocation.tool == "search_knowledge" for invocation in result.mcp_history)
    assert any(invocation.tool == "update_incident" for invocation in result.mcp_history)
    assert next(
        invocation.agent
        for invocation in result.mcp_history
        if invocation.tool == "get_incident"
    ) == "Commander Agent"
    assert next(
        invocation.agent
        for invocation in result.mcp_history
        if invocation.tool == "search_knowledge"
    ) == "Knowledge RAG Agent"
    assert next(
        invocation.agent
        for invocation in result.mcp_history
        if invocation.tool == "analyze_application_logs"
    ) == "Log Analysis Agent"

    synced = service_now.get_incident("INC0012345")
    assert synced is not None
    assert synced.state == IncidentState.RESOLVED
    assert synced.ai_analysis is not None
    assert synced.ai_analysis["verification"]["is_resolved"] is True
    store = SyntheticDataStore(tmp_path / "synthetic.sqlite3")
    assert store.jira_issue_for_incident("INC0012345") is None
    assert store.teams_messages("INC0012345")
    assert store.execution_summary()["successful"] > 0
    persisted = store.mcp_executions()
    assert any(
        row["tool"] == "search_knowledge"
        and row["agent"] == "Knowledge RAG Agent"
        for row in persisted
    )


def test_mcp_commander_escalates_failed_verification(tmp_path, monkeypatch):
    class FakeEmail:
        def send(self, to, subject, body):
            return "sent"

    monkeypatch.setattr(
        "plm_commander.agents.commander.MockEmail",
        FakeEmail,
    )
    service_now = MockServiceNow(data_dir=tmp_path)
    incident = _seed_incident(service_now, "INC0012348", tmp_path)
    commander = Commander(
        service_now=service_now,
        mcp_manager=_manager(tmp_path),
        mcp_enabled=True,
        approval_required=False,
        build_rag_index=False,
    )

    result = commander.run_incident(incident)

    assert result.agent_state == AgentExecutionState.ESCALATED
    assert result.verification is not None
    assert result.verification.is_resolved is False
    assert result.escalation is not None
    assert result.report is not None
    assert result.report.resolved is False

    synced = service_now.get_incident("INC0012348")
    assert synced is not None
    assert synced.state == IncidentState.PENDING_ESCALATION
    assert synced.ai_analysis["escalation"]["recommended_team"] == "Network Team"
    store = SyntheticDataStore(tmp_path / "synthetic.sqlite3")
    issue = store.jira_issue_for_incident("INC0012348")
    assert issue is not None
    assert issue["incident_number"] == "INC0012348"
    assert issue["assignee"] == "Alex Rivera"
    messages = store.teams_messages("INC0012348")
    assert any("Escalation for INC0012348" in row["message"] for row in messages)


def test_mcp_commander_pauses_for_engineer_approval(tmp_path, monkeypatch):
    class FakeEmail:
        def send(self, to, subject, body):
            return "sent"

    monkeypatch.setattr(
        "plm_commander.agents.commander.MockEmail",
        FakeEmail,
    )
    service_now = MockServiceNow(data_dir=tmp_path)
    incident = _seed_incident(service_now, "INC0012345", tmp_path)
    commander = Commander(
        service_now=service_now,
        mcp_manager=_manager(tmp_path),
        mcp_enabled=True,
        approval_required=True,
        build_rag_index=False,
    )

    result = commander.run_incident(incident)

    assert result.agent_state == AgentExecutionState.AWAITING_APPROVAL
    assert result.approval_status == "awaiting_engineer_approval"
    assert result.report is None
    assert result.automation.steps == []
    assert result.timeline

    pending = service_now.get_incident("INC0012345")
    assert pending is not None
    assert pending.approval is not None
    assert pending.approval.status == ApprovalStatus.AWAITING
    assert pending.lifecycle_status == "awaiting_approval"
    assert pending.extended["analysis_result"]["incident"]["number"] == "INC0012345"


def test_mcp_commander_resume_approved(tmp_path, monkeypatch):
    class FakeEmail:
        def send(self, to, subject, body):
            return "sent"

    monkeypatch.setattr(
        "plm_commander.agents.commander.MockEmail",
        FakeEmail,
    )
    service_now = MockServiceNow(data_dir=tmp_path)
    incident = _seed_incident(service_now, "INC0012345", tmp_path)
    commander = Commander(
        service_now=service_now,
        mcp_manager=_manager(tmp_path),
        mcp_enabled=True,
        approval_required=True,
        build_rag_index=False,
    )
    commander.run_incident(incident)

    result = commander.resume_incident(
        "INC0012345",
        approved=True,
        engineer="Engineer",
    )

    assert result.agent_state == AgentExecutionState.COMPLETED
    assert result.approval is not None
    assert result.approval.status == ApprovalStatus.APPROVED
    assert result.remediation is not None
    assert result.remediation.status == "completed"
    assert result.verification is not None
    assert result.verification.is_resolved is True

    synced = service_now.get_incident("INC0012345")
    assert synced is not None
    assert synced.state == IncidentState.RESOLVED
    assert synced.approval is not None
    assert synced.approval.status == ApprovalStatus.APPROVED
    assert synced.remediation is not None
    assert synced.remediation.status == "completed"
    assert synced.ai_analysis["verification"]["is_resolved"] is True


def test_mcp_commander_resume_rejected(tmp_path, monkeypatch):
    class FakeEmail:
        def send(self, to, subject, body):
            return "sent"

    monkeypatch.setattr(
        "plm_commander.agents.commander.MockEmail",
        FakeEmail,
    )
    service_now = MockServiceNow(data_dir=tmp_path)
    incident = _seed_incident(service_now, "INC0012345", tmp_path)
    commander = Commander(
        service_now=service_now,
        mcp_manager=_manager(tmp_path),
        mcp_enabled=True,
        approval_required=True,
        build_rag_index=False,
    )
    commander.run_incident(incident)

    result = commander.resume_incident(
        "INC0012345",
        approved=False,
        engineer="Engineer",
        reason="Risk is too high.",
    )

    assert result.agent_state == AgentExecutionState.ESCALATED
    assert result.approval is not None
    assert result.approval.status == ApprovalStatus.REJECTED
    assert result.remediation is None
    assert result.report is not None
    assert result.report.resolved is False

    synced = service_now.get_incident("INC0012345")
    assert synced is not None
    assert synced.state == IncidentState.PENDING_ESCALATION
    assert synced.approval is not None
    assert synced.approval.status == ApprovalStatus.REJECTED
    assert synced.remediation is None


def test_mcp_commander_remediation_failure_escalates(tmp_path, monkeypatch):
    class FakeEmail:
        def send(self, to, subject, body):
            return "sent"

    monkeypatch.setattr(
        "plm_commander.agents.commander.MockEmail",
        FakeEmail,
    )
    service_now = MockServiceNow(data_dir=tmp_path)
    incident = _seed_incident(service_now, "INC0012345", tmp_path)
    incident.extended["remediation_failure"] = True
    service_now.update_incident(incident)
    commander = Commander(
        service_now=service_now,
        mcp_manager=_manager(tmp_path),
        mcp_enabled=True,
        approval_required=True,
        build_rag_index=False,
    )
    commander.run_incident(incident)

    result = commander.resume_incident(
        "INC0012345",
        approved=True,
        engineer="Engineer",
    )

    assert result.agent_state == AgentExecutionState.ESCALATED
    assert result.remediation is not None
    assert result.remediation.status == "failed"
    assert result.verification is not None
    assert result.verification.is_resolved is False
    assert result.escalation is not None
    assert result.report is not None
    assert result.report.resolved is False

    synced = service_now.get_incident("INC0012345")
    assert synced is not None
    assert synced.state == IncidentState.PENDING_ESCALATION
    assert synced.remediation is not None
    assert synced.remediation.status == "failed"
