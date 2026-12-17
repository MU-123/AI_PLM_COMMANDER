"""Focused dashboard helper tests."""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path
from types import SimpleNamespace

from plm_commander.config import settings
from plm_commander.models import (
    AnalysisResult,
    ApprovalDecision,
    ApprovalStatus,
    Incident,
    Severity,
)
from plm_commander.servicenow.mock_service_now import MockServiceNow
from plm_commander.servicenow.seed import seed
from plm_commander.services.synthetic_data import SyntheticDataStore
from streamlit.testing.v1 import AppTest

from ui.views.approval import _approval_status
from ui.views.mcp import _status_rows
from ui.views.mcp_console import (
    _execution_rows,
    _load_server_inventory,
    _mapping_rows,
    _overview_values,
    _playground_gate_error,
    _test_server_tools,
    _tool_categories,
    _invoke_local_tool,
)
from ui.views import PAGE_ALIASES, SECTION_SUBVIEWS, VIEWS


def test_streamlit_app_renders_mcp_page_without_exception():
    app_path = Path(__file__).resolve().parents[1] / "ui" / "app.py"
    app = AppTest.from_file(app_path)
    app.run(timeout=30)
    app.radio[1].set_value("Integrations & MCP").run(timeout=30)

    assert not app.exception
    assert "Refresh Connections" in [button.label for button in app.button]
    assert "Test Connections" in [button.label for button in app.button]
    assert "Execute actual MCP tool" in [
        button.label for button in app.button
    ]
    assert "Reset synthetic demo data" in [
        button.label for button in app.button
    ]


def test_mcp_console_does_not_connect_when_disabled(monkeypatch):
    monkeypatch.setattr(settings, "mcp_enabled", False)
    app_path = Path(__file__).resolve().parents[1] / "ui" / "app.py"
    app = AppTest.from_file(app_path)
    app.run(timeout=30)
    app.radio[1].set_value("Integrations & MCP").run(timeout=30)

    assert not app.exception
    buttons = {button.label: button for button in app.button}
    assert buttons["Refresh Connections"].disabled
    assert buttons["Test Connections"].disabled


def test_local_mcp_inventory_discovers_all_32_tools():
    statuses, tools = _load_server_inventory()

    assert {status.name: status.status for status in statuses} == {
        "servicenow": "connected",
        "knowledge": "connected",
        "plm_operations": "connected",
    }
    assert {server: len(definitions) for server, definitions in tools.items()} == {
        "servicenow": 9,
        "knowledge": 5,
        "plm_operations": 18,
    }


def test_read_only_connection_probes_execute_and_persist_for_all_servers(
    tmp_path,
    monkeypatch,
):
    incident_dir = tmp_path / "incidents"
    incident_dir.mkdir()
    shutil.copyfile(
        settings.incident_dir / "INC0012345.json",
        incident_dir / "INC0012345.json",
    )
    synthetic_db = tmp_path / "synthetic.sqlite3"
    monkeypatch.setattr(settings, "incident_dir", incident_dir)
    monkeypatch.setattr(settings, "synthetic_db_path", synthetic_db)
    monkeypatch.setattr(settings, "chroma_path", tmp_path / "chroma")
    monkeypatch.setattr(
        settings,
        "knowledge_dir",
        settings.project_dir / "data" / "knowledge",
    )
    monkeypatch.setattr(settings, "embedding_backend", "fallback")

    results = _test_server_tools()

    assert {result["server"] for result in results} == {
        "servicenow",
        "knowledge",
        "plm_operations",
    }
    assert all(result["success"] for result in results)
    records = SyntheticDataStore(synthetic_db).mcp_executions()
    assert len(records) == 3
    assert {record["agent"] for record in records} == {
        "MCP Connection Test"
    }


def test_playground_executes_a_real_read_only_tool_with_persisted_result(
    tmp_path,
    monkeypatch,
):
    incident_dir = tmp_path / "incidents"
    database_path = tmp_path / "synthetic.sqlite3"
    service_now = MockServiceNow(data_dir=incident_dir)
    assert len(seed(service_now)) == 13
    monkeypatch.setattr(settings, "incident_dir", incident_dir)
    monkeypatch.setattr(settings, "synthetic_db_path", database_path)

    result = asyncio.run(
        _invoke_local_tool("servicenow", "list_incidents", {})
    )

    assert isinstance(result, list)
    assert len(result) == 13
    records = SyntheticDataStore(database_path).mcp_executions()
    assert len(records) == 1
    assert records[0]["tool"] == "list_incidents"
    assert records[0]["agent"] == "MCP Console"
    assert records[0]["success"] is True
    assert records[0]["result"] == result


def test_playground_gates_writes_and_restricted_operations():
    write_categories = ["Write operation", "Approval required"]
    restricted_categories = [*write_categories, "Restricted"]

    assert "approval decision" in _playground_gate_error(
        "update_incident",
        write_categories,
        "Pending",
        "",
        "",
        "",
        {},
    )
    assert _playground_gate_error(
        "update_incident",
        write_categories,
        "Rejected",
        "Engineer",
        "Not approved",
        "",
        {},
    ) is None
    assert "exactly match" in _playground_gate_error(
        "assign_incident",
        restricted_categories,
        "Approved",
        "Engineer",
        "Approved assignment",
        "",
        {},
    )
    assert "approved=true" in _playground_gate_error(
        "execute_mock_remediation",
        restricted_categories,
        "Approved",
        "Engineer",
        "Approved test",
        "execute_mock_remediation",
        {"approved": False},
    )
    assert _playground_gate_error(
        "get_incident",
        ["Read-only"],
        "Pending",
        "",
        "",
        "",
        {},
    ) is None


def test_mcp_metrics_and_agent_mapping_use_discovery_and_records():
    statuses = [
        SimpleNamespace(name="servicenow", status="connected"),
        SimpleNamespace(name="knowledge", status="connected"),
        SimpleNamespace(name="plm_operations", status="disconnected"),
    ]
    tools = {
        "servicenow": [{"name": "get_incident"}],
        "knowledge": [{"name": "search_knowledge"}],
    }
    executions = [
        {
            "id": 7,
            "server": "knowledge",
            "tool": "search_knowledge",
            "agent": "Knowledge RAG Agent",
            "success": True,
            "duration_ms": 14.5,
            "timestamp": "2026-12-17T08:00:00+00:00",
            "arguments": {"incident_number": "INC0012345"},
            "result": [],
            "error": "",
        }
    ]
    summary = {"total": 1, "successful": 1, "failed": 0}

    metrics = _overview_values(statuses, tools, summary, executions)
    history = _execution_rows(executions)
    mapping = _mapping_rows(tools, executions)

    assert metrics[0][1] == "2/3"
    assert metrics[1][1] == "2"
    assert metrics[-1][1] == "14.5 ms"
    assert history[0]["Incident ID"] == "INC0012345"
    assert history[0]["Agent"] == "Knowledge RAG Agent"
    assert any(
        row["Agent"] == "Knowledge RAG Agent"
        and row["Observed invocations"] == 1
        and row["Tools observed"] == "search_knowledge"
        for row in mapping
    )
    assert _tool_categories("servicenow", "get_incident") == ["Read-only"]
    assert _tool_categories("servicenow", "assign_incident") == [
        "Write operation",
        "Approval required",
        "Restricted",
    ]


def test_mcp_status_rows_handle_missing_optional_timestamp():
    status = SimpleNamespace(
        name="knowledge",
        status="disconnected",
        tools=[],
        error="",
    )

    assert _status_rows([status]) == [
        {
            "Server": "knowledge",
            "Status": "Disconnected",
            "Tools": 0,
            "Last successful connection": "-",
            "Error": "-",
        }
    ]


def test_approval_status_uses_backend_decision():
    incident = Incident(
        number="INC-UI",
        title="UI approval",
        priority=Severity.P3,
        approval=ApprovalDecision(
            status=ApprovalStatus.APPROVED,
            selected_action="Restart service",
        ),
    )
    result = AnalysisResult(
        incident=incident,
        approval=ApprovalDecision(
            status=ApprovalStatus.AWAITING,
            selected_action="Restart service",
        ),
    )

    assert _approval_status(result, incident) == "approved"


def test_approval_status_falls_back_to_result():
    incident = Incident(
        number="INC-UI",
        title="UI approval",
        priority=Severity.P3,
    )
    result = AnalysisResult(
        incident=incident,
        approval=ApprovalDecision(
            status=ApprovalStatus.AWAITING,
            selected_action="Restart service",
        ),
    )

    assert _approval_status(result, incident) == "awaiting"


def test_supportpilot_navigation_has_seven_sections():
    assert list(VIEWS) == [
        "Overview",
        "Incident Management",
        "AI Investigation",
        "Resolution Center",
        "Integrations & MCP",
        "Analytics",
        "Settings",
    ]
    assert set(VIEWS) == set(SECTION_SUBVIEWS)


def test_legacy_page_aliases_resolve_to_supportpilot_sections():
    assert PAGE_ALIASES["Live Execution Timeline"] == (
        "AI Investigation",
        "Agent Execution Timeline",
    )
    assert PAGE_ALIASES["Incident Verification"] == (
        "Resolution Center",
        "Verification",
    )
