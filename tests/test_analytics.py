"""Focused tests for analytics data, filters, comparisons, and exports."""

from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from streamlit.testing.v1 import AppTest

from ui.views import analytics
from plm_commander.models import (
    AgentExecutionRecord,
    AgentExecutionState,
    AnalysisResult,
    AutomationResult,
    AutomationStep,
    EventStatus,
    Incident,
    IncidentState,
    LogAnalysisResult,
    LogEvidence,
    MCPToolInvocation,
    Recommendation,
    ResolutionResult,
    RootCause,
    Severity,
    VerificationResult,
)
from plm_commander.services.analytics import (
    analysis_run_key,
    build_dashboard,
    export_rows,
    load_run_results,
    save_run_result,
)
from plm_commander.services.synthetic_data import SyntheticDataStore
from plm_commander.config import settings
from ui.views.analytics import _build_pdf

UTC = timezone.utc


def _dt(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed


def _incident(
    number: str,
    created: str,
    *,
    state: IncidentState = IncidentState.NEW,
    priority: Severity = Severity.P3,
    category: str = "Application",
    team: str = "PLM Support",
    resolved: str | None = None,
    extended: dict | None = None,
) -> Incident:
    created_at = _dt(created)
    return Incident(
        number=number,
        title=f"Incident {number}",
        priority=priority,
        state=state,
        category=category,
        assignment_group=team,
        created_at=created_at,
        updated_at=_dt(resolved or created),
        resolved_at=_dt(resolved) if resolved else None,
        extended=extended or {},
    )


def _run(
    incident: Incident,
    *,
    verified: bool | None,
    state: AgentExecutionState = AgentExecutionState.COMPLETED,
    automation: list[AutomationStep] | None = None,
    mcp: list[MCPToolInvocation] | None = None,
    cause: str = "Stale ENOVIA connection pool",
    status: EventStatus = EventStatus.COMPLETED,
) -> AnalysisResult:
    verification = (
        VerificationResult(
            is_resolved=verified,
            resolution_confidence=0.9 if verified else 0.2,
            incident_status="Resolved" if verified else "Pending Escalation",
        )
        if verified is not None
        else None
    )
    return AnalysisResult(
        incident=incident,
        agent_state=state,
        duration_seconds=4.0,
        verification=verification,
        root_cause=RootCause(cause=cause, confidence=0.9),
        incident_analysis={
            "primary_module": "ENOVIA",
            "affected_applications": ["ENOVIA"],
        },
        resolution=ResolutionResult(
            recommendations=[
                Recommendation(action="Restart the connector", confidence=0.9)
            ]
        ),
        automation=AutomationResult(steps=automation or []),
        execution_history=[
            AgentExecutionRecord(
                state=state,
                agent="Root Cause Analysis",
                status=status,
            )
        ],
        mcp_history=mcp or [],
    )


def _fixture_data(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "project_dir", tmp_path)
    log_dir = tmp_path / "data" / "logs"
    log_dir.mkdir(parents=True)
    (log_dir / "incident-a.log").write_text(
        '2026-01-03 11:00:00 ERROR svc msg="Connection refused"\n',
        encoding="utf-8",
    )
    incident_a = _incident(
        "INC-A",
        "2026-01-03T10:00:00",
        state=IncidentState.RESOLVED,
        priority=Severity.P1,
        team="PLM Team A",
        resolved="2026-01-03T11:00:00",
        extended={"sla_target_minutes": 90},
    )
    incident_a.log_file = "incident-a.log"
    incident_b = _incident(
        "INC-B",
        "2026-01-04T10:00:00",
        state=IncidentState.PENDING_ESCALATION,
        priority=Severity.P2,
        category="Authentication",
        team="PLM Team B",
        extended={
            "history": [
                {
                    "action": "state_changed",
                    "details": "Pending Escalation",
                    "timestamp": "2026-01-04T11:00:00+00:00",
                }
            ]
        },
    )
    incident_b.escalation_team = "PLM Team B"
    incident_b.escalation_reason = "Verification failed"
    incident_c = _incident(
        "INC-C",
        "2026-01-05T12:00:00",
        state=IncidentState.IN_PROGRESS,
        priority=Severity.P3,
        team="PLM Team A",
    )
    incident_d = _incident(
        "INC-D",
        "2026-01-02T09:00:00",
        state=IncidentState.RESOLVED,
        priority=Severity.P2,
        resolved="2026-01-02T10:00:00",
    )
    incident_e = _incident(
        "INC-E",
        "2026-01-01T09:00:00",
        priority=Severity.P4,
        category="Infrastructure",
    )
    success_call = MCPToolInvocation(
        server="plm_operations",
        tool="analyze_application_logs",
        arguments={"incident_number": "INC-A"},
        success=True,
        duration_ms=25,
    )
    failed_call = MCPToolInvocation(
        server="plm_operations",
        tool="analyze_application_logs",
        arguments={"incident_number": "INC-B"},
        success=False,
        error="tool failure",
        duration_ms=40,
    )
    run_a = _run(
        incident_a,
        verified=True,
        automation=[
            AutomationStep(
                name="Restart connector",
                status="completed",
                detail="mock action completed",
                result=True,
            )
        ],
        mcp=[success_call],
    )
    run_a.log_analysis = LogAnalysisResult(
        evidence=[LogEvidence(line="Connection refused", message="Connection refused")]
    )
    run_b = _run(
        incident_b,
        verified=False,
        automation=[
            AutomationStep(
                name="Clear cache",
                status="failed",
                detail="verification failed",
            )
        ],
        mcp=[failed_call],
        status=EventStatus.COMPLETED,
    )
    run_c = _run(
        incident_c,
        verified=None,
        state=AgentExecutionState.AWAITING_APPROVAL,
        automation=[
            AutomationStep(
                name="Restart service",
                status="skipped",
                detail="waiting for approval",
            )
        ],
    )
    return (
        [incident_a, incident_b, incident_c, incident_d, incident_e],
        [run_a, run_b, run_c],
        [success_call, failed_call],
    )


def test_dashboard_metrics_reconcile_to_incidents_and_verified_runs(
    tmp_path, monkeypatch
):
    incidents, runs, mcp_calls = _fixture_data(tmp_path, monkeypatch)
    data = build_dashboard(
        incidents + [incidents[0]],
        runs + [runs[0]],
        mcp_records=[
            {
                **call.model_dump(mode="json"),
                "timestamp": "2026-01-04T12:00:00+00:00",
            }
            for call in mcp_calls
        ],
    )

    assert data["total"] == 5
    assert data["open"] == 1
    assert data["in_progress"] == 1
    assert data["resolved"] == 2
    assert data["escalated"] == 1
    assert data["ai"]["total"] == 3
    assert data["ai"]["successful"] == 3
    assert data["ai"]["failed"] == 0
    assert data["ai"]["escalated"] == 1
    assert data["ai"]["awaiting_approval"] == 1
    assert data["ai"]["verified_outcomes"] == 2
    assert data["ai"]["resolution_accuracy"] == 0.5
    assert data["automation"]["attempted"] == 2
    assert data["automation"]["success_rate"] == 0.5
    assert data["mcp"]["total"] == 2
    assert data["mcp"]["successful"] == 1
    assert data["mcp"]["failed"] == 1
    assert sum(row["count"] for row in data["priority"]) == data["total"]
    assert sum(row["count"] for row in data["category"]) == data["total"]
    assert sum(row["total"] for row in data["team_workload"]) == data["total"]
    assert sum(row["count"] for row in data["trend_daily"]) == data["total"]
    assert sum(row["count"] for row in data["resolution_trend"]) == 2
    assert sum(row["count"] for row in data["escalation_trend"]) == 1
    assert data["backlog"] == 3
    assert data["sla"] == {
        "available": True,
        "total": 1,
        "measured": 1,
        "met": 1,
        "rate": 1.0,
    }
    assert data["root_cause"]["repeat_incidents"][0]["count"] == 3
    assert data["root_cause"]["modules"] == [{"module": "ENOVIA", "count": 3}]
    assert data["root_cause"]["errors"] == [
        {"error": "Connection refused", "count": 1}
    ]

    exported = export_rows(incidents + [incidents[0]], runs + [runs[0]])
    assert len(exported) == data["total"]
    row_a = next(row for row in exported if row["Incident"] == "INC-A")
    assert row_a["Status"] == "Resolved"
    assert row_a["Priority"] == "P1"
    assert row_a["Assigned_Team"] == "PLM Team A"
    assert row_a["AI_Verified_Resolution"] is True
    assert row_a["AI_Run_Reference"].startswith("INC-A@")
    assert row_a["Root_Cause"] == "Stale ENOVIA connection pool"
    assert row_a["Resolved_At"] == "2026-01-03T11:00:00+00:00"


def test_filters_are_inclusive_multi_select_and_clear_to_all(tmp_path, monkeypatch):
    incidents, runs, _ = _fixture_data(tmp_path, monkeypatch)
    current = build_dashboard(
        incidents,
        runs,
        start=date(2026, 1, 3),
        end=date(2026, 1, 4),
        priorities={"P1", "P2"},
        categories={"Application", "Authentication"},
        statuses={"Resolved", "Pending Escalation"},
        teams={"PLM Team A", "PLM Team B"},
        mcp_records=[],
    )
    assert current["total"] == 2
    assert current["incident_count"] == 2

    cleared = build_dashboard(
        incidents,
        runs,
        priorities=set(),
        categories=set(),
        statuses=set(),
        teams=set(),
        mcp_records=[],
    )
    assert cleared["total"] == 5

    rows = export_rows(
        incidents,
        runs,
        start=date(2026, 1, 3),
        end=date(2026, 1, 3),
        priorities={"P1"},
        categories={"Application"},
        statuses={"Resolved"},
        teams={"PLM Team A"},
    )
    assert [row["Incident"] for row in rows] == ["INC-A"]


def test_comparison_uses_real_equal_period_baselines_and_zero_has_no_percent(
    tmp_path, monkeypatch
):
    incidents, runs, _ = _fixture_data(tmp_path, monkeypatch)
    data = build_dashboard(
        incidents,
        runs,
        start=date(2026, 1, 3),
        end=date(2026, 1, 4),
        mcp_records=[],
    )
    assert data["comparison"]["incident_count"] == 2
    assert data["comparison"]["resolution_rate"] == 0.5
    assert data["comparison"]["previous_start"] == "2026-01-01"
    assert data["comparison"]["previous_end"] == "2026-01-02"
    escalated = next(row for row in data["kpis"] if row["key"] == "escalated")
    assert escalated["value"] == 1
    assert escalated["previous"] == 0
    assert escalated["change"] == 1
    assert escalated["pct"] is None

    no_period = build_dashboard(incidents, runs, mcp_records=[])
    total = next(row for row in no_period["kpis"] if row["key"] == "total")
    assert total["previous"] is None
    assert total["pct"] is None


def test_utc_date_boundaries_include_timestamp_on_end_date():
    incident = _incident(
        "INC-TZ",
        "2026-01-03T00:30:00+02:00",
    )
    on_utc_jan_2 = build_dashboard(
        [incident],
        [],
        start=date(2026, 1, 2),
        end=date(2026, 1, 2),
        mcp_records=[],
    )
    on_utc_jan_3 = build_dashboard(
        [incident],
        [],
        start=date(2026, 1, 3),
        end=date(2026, 1, 3),
        mcp_records=[],
    )
    assert on_utc_jan_2["total"] == 1
    assert on_utc_jan_3["total"] == 0


def test_empty_and_missing_evidence_are_explicit():
    data = build_dashboard([], [], mcp_records=[])
    assert data["total"] == 0
    assert data["trend_daily"] == []
    assert data["status_series"] == []
    assert data["ai"]["total"] == 0
    assert data["mcp"]["total"] == 0
    assert not data["sla"]["available"]
    assert sum(row["count"] for row in data["priority"]) == 0
    assert not next(row for row in data["kpis"] if row["key"] == "mttr")["available"]
    assert export_rows([], []) == []

    incident = _incident("INC-MISSING", "2026-01-03T00:00:00")
    sparse = build_dashboard([incident], [], mcp_records=[])
    assert sparse["total"] == 1
    assert sparse["root_cause"]["root_causes"] == []
    assert sparse["root_cause"]["recommendations"] == []


def test_failed_ai_analysis_is_not_a_verified_resolution():
    incident = _incident("INC-FAIL", "2026-01-03T00:00:00")
    failed_run = _run(
        incident,
        verified=None,
        state=AgentExecutionState.FAILED,
        status=EventStatus.FAILED,
    )
    data = build_dashboard([incident], [failed_run], mcp_records=[])
    assert data["ai"]["total"] == 1
    assert data["ai"]["failed"] == 1
    assert data["ai"]["verified_outcomes"] == 0
    assert data["ai"]["resolution_accuracy"] == 0
    accuracy = next(row for row in data["kpis"] if row["key"] == "accuracy")
    assert accuracy["available"] is False


def test_persisted_incident_verification_fills_missing_run_history():
    incident = _incident(
        "INC-LEGACY",
        "2026-01-03T00:00:00",
        state=IncidentState.RESOLVED,
        resolved="2026-01-03T01:00:00",
    )
    incident.ai_analysis = {
        "verification": {
            "is_resolved": True,
            "resolution_confidence": 0.8,
        }
    }

    data = build_dashboard([incident], [], mcp_records=[])
    accuracy = next(row for row in data["kpis"] if row["key"] == "accuracy")
    confidence = next(row for row in data["kpis"] if row["key"] == "confidence")
    exported = export_rows([incident], [])

    assert data["ai"]["total"] == 0
    assert data["ai"]["verified_outcomes"] == 1
    assert data["ai"]["resolution_accuracy"] == 1.0
    assert accuracy["available"] is True
    assert confidence["value"] == 0.8
    assert exported[0]["AI_Verified_Resolution"] is True


def test_persisted_ai_run_history_is_append_only_and_duplicate_safe(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(settings, "project_dir", tmp_path)
    incident = _incident("INC-HISTORY", "2026-01-03T00:00:00")
    first = _run(incident, verified=True)
    second = _run(incident, verified=False)
    second.duration_seconds = 8.0
    second.timeline = [{"agent": "Commander", "status": "completed", "ts": "2026-01-04T00:00:00+00:00"}]
    resumed = first.model_copy(deep=True)
    resumed.approval_status = "approved"
    resumed.incident.updated_at = _dt("2026-01-03T00:05:00")

    save_run_result(first)
    save_run_result(resumed)
    assert len(load_run_results()) == 1
    assert load_run_results()[0].approval_status == "approved"
    save_run_result(second)
    save_run_result(second)

    history = load_run_results()
    assert len(history) == 2
    assert {analysis_run_key(result) for result in history} == {
        analysis_run_key(resumed),
        analysis_run_key(second),
    }


def test_mcp_execution_store_and_pdf_export_use_selected_snapshot(
    tmp_path, monkeypatch
):
    incidents, runs, calls = _fixture_data(tmp_path, monkeypatch)
    store = SyntheticDataStore(tmp_path / "synthetic.sqlite3")
    for call in calls:
        store.record_mcp_execution(
            server=call.server,
            tool=call.tool,
            success=call.success,
            arguments=call.arguments,
            result=call.result,
            error=call.error,
            duration_ms=call.duration_ms,
        )
    stored_calls = store.mcp_executions()
    assert len(stored_calls) == 2
    assert stored_calls[0]["success"] is True
    assert stored_calls[1]["success"] is False

    data = build_dashboard(
        incidents,
        runs,
        start=date(2026, 1, 3),
        end=date(2026, 1, 4),
        priorities={"P1", "P2"},
        categories={"Application", "Authentication"},
        statuses={"Resolved", "Pending Escalation"},
        teams={"PLM Team A", "PLM Team B"},
        mcp_records=stored_calls,
    )
    rows = export_rows(
        incidents,
        runs,
        start=date(2026, 1, 3),
        end=date(2026, 1, 4),
        priorities={"P1", "P2"},
        categories={"Application", "Authentication"},
        statuses={"Resolved", "Pending Escalation"},
        teams={"PLM Team A", "PLM Team B"},
    )
    pdf = _build_pdf(data, rows)
    assert pdf.startswith(b"%PDF")
    assert data["total"] == len(rows) == 2
    assert data["filters"]["start"] == "2026-01-03"
    assert data["filters"]["end"] == "2026-01-04"
    assert b"2026-01-03" in pdf
    assert b"INC-A" in pdf
    assert b"PLM Team A" in pdf


def test_mcp_approval_decisions_are_persisted(tmp_path):
    store = SyntheticDataStore(tmp_path / "synthetic.sqlite3")

    store.record_mcp_approval(
        server="servicenow",
        tool="assign_incident",
        approved=True,
        approver="Engineer",
        reason="Approved for the incident workflow",
        incident_number="INC0012345",
    )
    store.record_mcp_approval(
        server="plm_operations",
        tool="execute_mock_remediation",
        approved=False,
        approver="Engineer",
        reason="Do not run the proposed action",
        incident_number="INC0012345",
    )

    decisions = store.mcp_approval_decisions()

    assert [decision["decision"] for decision in decisions] == [
        "rejected",
        "approved",
    ]
    assert decisions[0]["incident_number"] == "INC0012345"
    assert decisions[1]["approver"] == "Engineer"


def test_mcp_execution_schema_migrates_legacy_records(tmp_path):
    database_path = tmp_path / "synthetic.sqlite3"
    with sqlite3.connect(database_path) as db:
        db.execute(
            """CREATE TABLE mcp_executions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                server TEXT NOT NULL,
                tool TEXT NOT NULL,
                success INTEGER NOT NULL,
                arguments_json TEXT NOT NULL,
                result_json TEXT,
                error TEXT NOT NULL DEFAULT '',
                duration_ms REAL NOT NULL,
                created_at TEXT NOT NULL
            )"""
        )
        db.execute(
            """INSERT INTO mcp_executions
               (server, tool, success, arguments_json, result_json,
                error, duration_ms, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                "knowledge",
                "search_knowledge",
                1,
                "{}",
                "[]",
                "",
                12.5,
                "2026-12-17T08:00:00+00:00",
            ),
        )

    store = SyntheticDataStore(database_path)

    assert store.mcp_executions()[0]["agent"] == ""
    store.record_mcp_execution(
        server="knowledge",
        tool="search_knowledge",
        success=True,
        arguments={},
        result=[],
        error="",
        duration_ms=9.5,
        agent="Knowledge RAG Agent",
    )
    assert store.mcp_executions()[1]["agent"] == "Knowledge RAG Agent"


def test_analytics_page_filters_refresh_reset_and_exports(monkeypatch):
    now = datetime.now(UTC)
    incidents = [
        Incident(
            number="INC-TODAY",
            title="Today",
            priority=Severity.P1,
            state=IncidentState.NEW,
            category="Application",
            assignment_group="Team A",
            created_at=now,
            updated_at=now,
        ),
        Incident(
            number="INC-YESTERDAY",
            title="Yesterday",
            priority=Severity.P2,
            state=IncidentState.IN_PROGRESS,
            category="Authentication",
            assignment_group="Team B",
            created_at=now - timedelta(days=1),
            updated_at=now - timedelta(days=1),
        ),
    ]

    class EmptyMCPStore:
        def mcp_executions(self):
            return []

    monkeypatch.setattr(analytics, "get_incidents", lambda: incidents)
    monkeypatch.setattr(analytics, "completed_runs", lambda: [])
    monkeypatch.setattr(analytics, "SyntheticDataStore", EmptyMCPStore)

    app_path = Path(__file__).resolve().parents[1] / "ui" / "app.py"
    app = AppTest.from_file(app_path).run(timeout=60)
    app.radio[-1].set_value("Analytics").run(timeout=90)
    assert not app.exception
    assert "Showing 2 incidents" in next(
        caption.value for caption in app.caption if "Showing" in caption.value
    )
    assert [button.label for button in app.get("download_button")] == [
        "📥 Export CSV",
        "📄 Export PDF",
    ]

    range_widget = next(widget for widget in app.radio if widget.label == "Range")
    range_widget.set_value("Today").run(timeout=90)
    assert "Showing 1 incidents" in next(
        caption.value for caption in app.caption if "Showing" in caption.value
    )
    range_widget = next(widget for widget in app.radio if widget.label == "Range")
    range_widget.set_value("Last 7 Days").run(timeout=90)
    assert "Showing 2 incidents" in next(
        caption.value for caption in app.caption if "Showing" in caption.value
    )
    range_widget = next(widget for widget in app.radio if widget.label == "Range")
    range_widget.set_value("Last 30 Days").run(timeout=90)
    assert "Showing 2 incidents" in next(
        caption.value for caption in app.caption if "Showing" in caption.value
    )

    priority = next(widget for widget in app.multiselect if widget.label == "Priority")
    priority.set_value(["P1", "P2"]).run(timeout=90)
    category = next(widget for widget in app.multiselect if widget.label == "Category")
    category.set_value(["Application", "Authentication"]).run(timeout=90)
    status = next(widget for widget in app.multiselect if widget.label == "Status")
    status.set_value(["New", "In Progress"]).run(timeout=90)
    team = next(widget for widget in app.multiselect if widget.label == "Assigned Team")
    team.set_value(["Team A", "Team B"]).run(timeout=90)
    assert "Showing 2 incidents" in next(
        caption.value for caption in app.caption if "Showing" in caption.value
    )
    priority = next(widget for widget in app.multiselect if widget.label == "Priority")
    priority.set_value([]).run(timeout=90)
    assert "Showing 2 incidents" in next(
        caption.value for caption in app.caption if "Showing" in caption.value
    )
    for label in ("Category", "Status", "Assigned Team"):
        widget = next(item for item in app.multiselect if item.label == label)
        widget.set_value([]).run(timeout=90)

    range_widget = next(widget for widget in app.radio if widget.label == "Range")
    range_widget.set_value("Custom").run(timeout=90)
    start_widget = next(widget for widget in app.date_input if widget.label == "From")
    start_widget.set_value((now - timedelta(days=1)).date()).run(timeout=90)
    end_widget = next(widget for widget in app.date_input if widget.label == "To")
    end_widget.set_value(now.date()).run(timeout=90)
    assert "Showing 2 incidents" in next(
        caption.value for caption in app.caption if "Showing" in caption.value
    )

    next(button for button in app.button if button.label == "Reset Filters").click().run(timeout=90)
    assert not app.exception
    assert "Showing 2 incidents" in next(
        caption.value for caption in app.caption if "Showing" in caption.value
    )
    next(button for button in app.button if button.label == "⟳ Refresh").click().run(timeout=90)
    assert not app.exception
