"""API endpoint tests using httpx + FastAPI TestClient."""

import pytest
from fastapi.testclient import TestClient

from api.main import app
from plm_commander.models import MCPServerStatus, MCPToolDefinition


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["rag_chunks"] > 0


def test_list_incidents(client):
    r = client.get("/api/incidents")
    assert r.status_code == 200
    numbers = [i["number"] for i in r.json()]
    assert "INC0012345" in numbers


def test_get_incident(client):
    r = client.get("/api/incidents/INC0012345")
    assert r.status_code == 200
    assert r.json()["title"] == "CATIA Check-in Failed"


def test_get_incident_404(client):
    assert client.get("/api/incidents/NOPE").status_code == 404


def test_analyze_incident(client):
    r = client.post("/api/incidents/INC0012345/analyze")
    assert r.status_code == 200
    body = r.json()
    assert body["number"] == "INC0012345"
    assert body["result"]["root_cause"]["confidence"] > 0
    assert body["result"]["report"]["incident_number"] == "INC0012345"
    assert body["timeline"]


def test_analyze_404(client):
    assert client.post("/api/incidents/NOPE/analyze").status_code == 404


def test_rca_and_download(client):
    client.post("/api/incidents/INC0012345/analyze")
    r = client.get("/api/incidents/INC0012345/rca")
    assert r.status_code == 200
    assert "# RCA Report" in r.json()["report_markdown"]

    dl = client.get("/api/incidents/INC0012345/rca/download")
    assert dl.status_code == 200
    assert "text/markdown" in dl.headers["content-type"]


def test_dashboard(client):
    r = client.get("/api/dashboard")
    assert r.status_code == 200
    body = r.json()
    assert body["total_incidents"] > 0
    assert body["trend_extension"]


def test_agent_and_rag_history(client):
    client.post("/api/incidents/INC0012345/analyze")

    agent = client.get("/api/agent/history")
    assert agent.status_code == 200
    assert any(
        item["incident_number"] == "INC0012345"
        for item in agent.json()["history"]
    )

    incident_agent = client.get(
        "/api/incidents/INC0012345/agent/history"
    )
    assert incident_agent.status_code == 200
    assert incident_agent.json()["history"][0]["timeline"]

    rag = client.get("/api/incidents/INC0012345/rag/history")
    assert rag.status_code == 200
    body = rag.json()
    assert body["attempts"]
    assert body["validated_hits"]
    assert body["reasoning_context"]["provider"] == "deterministic-mock"

    missing = client.get("/api/incidents/NOPE/rag/history")
    assert missing.status_code == 404


def test_mcp_health_and_tools(client, monkeypatch):
    class FakeManager:
        def __init__(self):
            self.statuses = [
                MCPServerStatus(
                    name="servicenow",
                    status="connected",
                    tools=["get_incident"],
                )
            ]
            self.tools = {
                "servicenow": [
                    MCPToolDefinition(
                        server="servicenow",
                        name="get_incident",
                        input_schema={
                            "type": "object",
                            "properties": {"number": {"type": "string"}},
                            "required": ["number"],
                        },
                    )
                ]
            }

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc_value, traceback):
            return None

    monkeypatch.setattr("api.routes.mcp.MCPManager", FakeManager)

    health = client.get("/api/mcp/health")
    assert health.status_code == 200
    assert health.json()["servers"][0]["status"] == "connected"

    tools = client.get("/api/mcp/tools")
    assert tools.status_code == 200
    assert tools.json()["servers"]["servicenow"][0]["name"] == "get_incident"


def test_approval_and_remediation_api_contract(client):
    approval = client.post(
        "/api/incidents/INC0012345/approval",
        json={
            "approved": True,
            "engineer": "Engineer",
            "reason": "Approved",
        },
    )
    assert approval.status_code == 409

    rejected = client.post(
        "/api/incidents/INC0012345/remediation",
        json={
            "action": "Restart ENOVIA Connector service",
            "approved": False,
        },
    )
    assert rejected.status_code == 400

    missing = client.post(
        "/api/incidents/NOPE/remediation",
        json={
            "action": "Restart ENOVIA Connector service",
            "approved": True,
        },
    )
    assert missing.status_code == 404


def test_approval_and_remediation_api_success(client, monkeypatch):
    class FakeResult:
        def model_dump(self, mode):
            return {
                "incident": {"number": "INC0012345"},
                "approval_status": "approved",
            }

    monkeypatch.setattr(
        "api.routes.approval.default_orchestrator.submit_approval",
        lambda number, approved, engineer, reason: FakeResult(),
    )

    approval = client.post(
        "/api/incidents/INC0012345/approval",
        json={
            "approved": True,
            "engineer": "Engineer",
            "reason": "Approved",
        },
    )
    assert approval.status_code == 200
    assert approval.json()["approval_status"] == "approved"

    async def fake_invoke(server_name, tool_name, arguments):
        return {
            "incident_number": "INC0012345",
            "action": arguments["action"],
            "approved": True,
            "mock": True,
        }

    monkeypatch.setattr(
        "api.routes.approval.invoke_mcp_tool",
        fake_invoke,
    )
    remediation = client.post(
        "/api/incidents/INC0012345/remediation",
        json={
            "action": "Restart ENOVIA Connector service",
            "approved": True,
        },
    )
    assert remediation.status_code == 200
    assert remediation.json()["mock"] is True


def test_verification_results(client):
    client.post("/api/incidents/INC0012345/analyze")
    r = client.get("/api/incidents/INC0012345/verification")
    assert r.status_code == 200
    body = r.json()
    assert body["incident_number"] == "INC0012345"
    assert body["verification"]["is_resolved"] is True
    assert body["incident_state"] == "Resolved"

    missing = client.get("/api/incidents/NOPE/verification")
    assert missing.status_code == 404