"""Focused dashboard helper tests."""

from __future__ import annotations

from plm_commander.models import (
    AnalysisResult,
    ApprovalDecision,
    ApprovalStatus,
    Incident,
    Severity,
)
from ui.views.approval import _approval_status
from ui.views import PAGE_ALIASES, SECTION_SUBVIEWS, VIEWS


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
