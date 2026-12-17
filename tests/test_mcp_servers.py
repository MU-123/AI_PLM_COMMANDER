"""In-process MCP server tool tests."""

from __future__ import annotations

import asyncio

from mcp import Client

from plm_commander.mcp_servers import knowledge_server, plm_operations_server
from plm_commander.mcp_servers.servicenow_server import mcp as servicenow_mcp
from plm_commander.models import Incident, Severity
from plm_commander.rag.knowledge_service import KnowledgeService
from plm_commander.services.remediation import MockRemediationExecutor
from plm_commander.services.synthetic_data import SyntheticDataStore


def test_servicenow_mcp_tools_discover_and_update(monkeypatch, tmp_path):
    from plm_commander.servicenow.mock_service_now import MockServiceNow

    service_now = MockServiceNow(data_dir=tmp_path)
    monkeypatch.setattr(
        "plm_commander.mcp_servers.servicenow_server._service_now",
        service_now,
    )

    async def run():
        async with Client(servicenow_mcp) as client:
            listed = await client.list_tools()
            assert {tool.name for tool in listed.tools} == {
                "get_incident",
                "list_incidents",
                "update_incident",
                "add_work_notes",
                "assign_incident",
                "update_incident_state",
                "submit_approval",
                "create_incident",
                "get_incident_history",
            }
            payload = Incident(
                number="INC-MCP",
                title="MCP incident",
                priority=Severity.P3,
            ).model_dump(mode="json")
            updated = await client.call_tool(
                "update_incident",
                {"incident": payload},
            )
            assert updated.is_error is False
            assert updated.structured_content["number"] == "INC-MCP"

            assigned = await client.call_tool(
                "assign_incident",
                {
                    "number": "INC-MCP",
                    "assignment_group": "PLM Support L2",
                    "assigned_to": "Engineer",
                },
            )
            assert assigned.structured_content["assigned_to"] == "Engineer"

            state = await client.call_tool(
                "update_incident_state",
                {"number": "INC-MCP", "state": "Resolved"},
            )
            assert state.structured_content["state"] == "Resolved"

            approval = await client.call_tool(
                "submit_approval",
                {
                    "number": "INC-MCP",
                    "approved": True,
                    "selected_action": "Restart service",
                    "engineer": "Engineer",
                },
            )
            assert approval.structured_content["approval"]["status"] == "approved"
            history = await client.call_tool(
                "get_incident_history", {"number": "INC-MCP"}
            )
            actions = {
                item["action"]
                for item in history.structured_content["result"]
            }
            assert {"updated", "assigned", "state_changed", "approval"} <= actions

            created = await client.call_tool(
                "create_incident",
                {
                    "incident": Incident(
                        number="INC-MCP-NEW",
                        title="Created through MCP",
                        priority=Severity.P4,
                    ).model_dump(mode="json")
                },
            )
            assert created.is_error is False
            duplicate = await client.call_tool(
                "create_incident",
                {
                    "incident": Incident(
                        number="INC-MCP-NEW",
                        title="Should not replace the first incident",
                        priority=Severity.P1,
                    ).model_dump(mode="json")
                },
            )
            assert duplicate.structured_content["title"] == "Created through MCP"
            created_history = await client.call_tool(
                "get_incident_history", {"number": "INC-MCP-NEW"}
            )
            assert (
                created_history.structured_content["result"][0]["action"]
                == "created"
            )

    asyncio.run(run())


def test_knowledge_mcp_searches_existing_index(monkeypatch, vector_store):
    monkeypatch.setattr(
        knowledge_server,
        "_knowledge",
        KnowledgeService(store=vector_store),
    )

    async def run():
        async with Client(knowledge_server.mcp) as client:
            listed = await client.list_tools()
            assert {tool.name for tool in listed.tools} == {
                "search_knowledge",
                "retrieve_runbook",
                "search_historical_tickets",
                "search_sops",
                "get_document_metadata",
            }
            result = await client.call_tool(
                "search_knowledge",
                {
                    "query": "CATIA check-in connection timeout",
                    "incident_number": "INC0012345",
                    "top_k": 3,
                },
            )
            assert result.is_error is False
            assert result.structured_content

    asyncio.run(run())


def test_plm_operations_mcp_logs_status_and_approval_gate(
    monkeypatch,
    seeded_service_now,
    tmp_path,
):
    monkeypatch.setattr(
        plm_operations_server,
        "_service_now",
        seeded_service_now,
    )
    monkeypatch.setattr(
        plm_operations_server,
        "_remediation",
        MockRemediationExecutor(seeded_service_now),
    )
    monkeypatch.setattr(
        plm_operations_server,
        "_synthetic",
        SyntheticDataStore(tmp_path / "synthetic.sqlite3"),
    )

    async def run():
        async with Client(plm_operations_server.mcp) as client:
            listed = await client.list_tools()
            assert {tool.name for tool in listed.tools} == {
                "analyze_application_logs",
                "get_plm_system_status",
                "search_related_incidents",
                "create_mock_jira_ticket",
                "send_mock_teams_notification",
                "execute_mock_remediation",
                "create_synthetic_jira_issue",
                "get_synthetic_jira_issue",
                "update_synthetic_jira_issue",
                "add_synthetic_jira_comment",
                "assign_synthetic_jira_issue",
                "get_synthetic_jira_history",
                "create_synthetic_teams_channel",
                "send_synthetic_incident_notification",
                "generate_synthetic_escalation_notification",
                "simulate_synthetic_engineer_response",
                "get_synthetic_teams_messages",
                "get_monitoring_diagnostics",
            }
            logs = await client.call_tool(
                "analyze_application_logs",
                {"incident_number": "INC0012345"},
            )
            assert logs.is_error is False
            assert logs.structured_content["primary_error"]["error_type"] == (
                "ENOVIA_CONNECTION_TIMEOUT"
            )

            status = await client.call_tool(
                "get_plm_system_status",
                {"incident_number": "INC0012345"},
            )
            assert status.structured_content["health_check"] == "FAIL"
            assert status.structured_content["critical_metrics"]

            rejected = await client.call_tool(
                "execute_mock_remediation",
                {
                    "incident_number": "INC0012345",
                    "action": "Restart ENOVIA Connector service",
                    "approved": False,
                },
            )
            assert rejected.is_error is True

    asyncio.run(run())
