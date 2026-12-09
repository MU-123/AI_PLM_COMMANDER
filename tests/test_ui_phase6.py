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
