"""Focused dashboard helper tests."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from plm_commander.models import (
    AnalysisResult,
    ApprovalDecision,
    ApprovalStatus,
    Incident,
    Severity,
)
from streamlit.testing.v1 import AppTest

from ui.views.approval import _approval_status
from ui.views.mcp import _status_rows
from ui.views import PAGE_ALIASES, SECTION_SUBVIEWS, VIEWS


def test_streamlit_app_renders_mcp_page_without_exception():
    app_path = Path(__file__).resolve().parents[1] / "ui" / "app.py"
    app = AppTest.from_file(app_path)
    app.run(timeout=30)
    app.radio[1].set_value("Integrations & MCP").run(timeout=30)

    assert not app.exception
    assert "Refresh Status" in [button.label for button in app.button]
    assert "Test Connections" in [button.label for button in app.button]
    assert "Reset Synthetic Demo Data" in [button.label for button in app.button]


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
