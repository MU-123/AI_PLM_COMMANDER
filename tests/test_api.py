"""API endpoint tests using httpx + FastAPI TestClient."""

import pytest
from fastapi.testclient import TestClient

from api.main import app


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