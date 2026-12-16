"""Persistence and protocol tests for the synthetic enterprise integrations."""

from __future__ import annotations

import asyncio

from mcp import Client

from plm_commander.mcp_servers import plm_operations_server
from plm_commander.models import Incident, Severity
from plm_commander.servicenow.mock_service_now import MockServiceNow
from plm_commander.services.synthetic_data import SyntheticDataStore


def _incident(number: str = "INC-SYN-1") -> Incident:
    return Incident(
        number=number,
        title="High CPU utilization on PLM worker",
        priority=Severity.P2,
        description="High CPU utilization at 96% during synthetic batch execution.",
        expected_root_cause="Runaway synthetic worker batch",
    )


def test_synthetic_jira_is_persistent_linked_and_idempotent(tmp_path):
    store = SyntheticDataStore(tmp_path / "synthetic.sqlite3")
    incident = _incident().model_dump(mode="json")

    issue = store.create_jira_issue(incident, "Investigate worker CPU")
    repeated = store.create_jira_issue(incident, "Duplicate request")

    assert issue["issue_key"] == "SUP-2500"
    assert repeated["issue_key"] == issue["issue_key"]
    assert repeated["incident_number"] == incident["number"]
    store.update_jira_issue(issue["issue_key"], priority="P1", status="In Progress")
    store.assign_jira_issue(issue["issue_key"], "Mira Chen")
    store.add_jira_comment(issue["issue_key"], "Monitoring data attached.")

    reopened = SyntheticDataStore(tmp_path / "synthetic.sqlite3")
    saved = reopened.get_jira_issue(issue["issue_key"])
    assert saved is not None
    assert saved["priority"] == "P1"
    assert saved["status"] == "In Progress"
    assert saved["assignee"] == "Mira Chen"
    assert len(reopened.jira_history(issue["issue_key"])) >= 4


def test_monitoring_is_deterministic_and_incident_linked(tmp_path):
    store = SyntheticDataStore(tmp_path / "synthetic.sqlite3")
    incident = _incident().model_dump(mode="json")

    diagnostics = store.monitoring_diagnostics(incident)
    repeated = store.monitoring_diagnostics(incident)

    cpu = next(m for m in diagnostics["metrics"] if m["metric"] == "cpu_utilization")
    assert cpu["value"] == 96.0
    assert cpu["status"] == "critical"
    assert diagnostics["events"] == repeated["events"]
    assert diagnostics["incident_number"] == incident["number"]
    assert diagnostics["events"]


def test_repeated_seed_and_reset_do_not_duplicate_synthetic_records(tmp_path):
    store = SyntheticDataStore(tmp_path / "synthetic.sqlite3")
    incident = _incident().model_dump(mode="json")

    store.seed_incidents([incident])
    store.seed_incidents([incident])
    first_channel = store.create_teams_channel(incident)
    second_channel = store.create_teams_channel(incident)
    counts = store.execution_summary()["integrations"]

    assert first_channel["channel_id"] == second_channel["channel_id"]
    assert counts["incidents"] == 1
    assert counts["monitoring_metrics"] == 6
    assert counts["monitoring_events"] == 2

    store.reset()
    assert store.execution_summary()["integrations"]["incidents"] == 0
    issue = store.create_jira_issue(incident, "After reset")
    assert issue["issue_key"] == "SUP-2500"


def test_plm_mcp_executes_synthetic_jira_teams_and_monitoring(
    tmp_path, monkeypatch
):
    service_now = MockServiceNow(data_dir=tmp_path / "incidents")
    incident = _incident("INC-SYN-MCP")
    service_now.create_incident(incident)
    store = SyntheticDataStore(tmp_path / "synthetic.sqlite3")
    monkeypatch.setattr(plm_operations_server, "_service_now", service_now)
    monkeypatch.setattr(plm_operations_server, "_synthetic", store)

    async def run():
        async with Client(plm_operations_server.mcp) as client:
            discovered = {tool.name for tool in (await client.list_tools()).tools}
            assert "create_synthetic_jira_issue" in discovered
            assert "get_monitoring_diagnostics" in discovered
            created = await client.call_tool(
                "create_synthetic_jira_issue",
                {
                    "incident_number": incident.number,
                    "summary": "Investigate CPU",
                    "description": "CPU evidence",
                    "priority": "P2",
                },
            )
            assert created.is_error is False
            issue_key = created.structured_content["issue_key"]
            comment = await client.call_tool(
                "add_synthetic_jira_comment",
                {"issue_key": issue_key, "comment": "CPU metrics attached"},
            )
            assert comment.is_error is False
            notification = await client.call_tool(
                "send_synthetic_incident_notification",
                {"incident_number": incident.number},
            )
            assert notification.is_error is False
            messages = await client.call_tool(
                "get_synthetic_teams_messages",
                {"incident_number": incident.number},
            )
            assert messages.structured_content
            diagnostics = await client.call_tool(
                "get_monitoring_diagnostics",
                {"incident_number": incident.number},
            )
            assert diagnostics.structured_content["events"]

    asyncio.run(run())
