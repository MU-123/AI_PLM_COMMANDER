"""Shared fixtures for the pytest suite.

Tests run with the offline fallback embedder against a temporary ChromaDB
store and a temporary ServiceNow so they are fast, isolated and deterministic.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from plm_commander.rag.embedder import FallbackEmbeddingProvider
from plm_commander.rag.loader import build_index
from plm_commander.rag.vector_store import VectorStore
from plm_commander.servicenow.mock_service_now import MockServiceNow
from plm_commander.servicenow.seed import seed


@pytest.fixture()
def tmp_dir() -> Path:
    return Path(tempfile.mkdtemp())


@pytest.fixture()
def service_now(tmp_dir: Path) -> MockServiceNow:
    return MockServiceNow(data_dir=tmp_dir / "incidents")


@pytest.fixture()
def seeded_service_now(service_now: MockServiceNow) -> MockServiceNow:
    seed(service_now)
    return service_now


@pytest.fixture()
def vector_store(tmp_dir: Path) -> VectorStore:
    store = VectorStore(persist_path=tmp_dir / "chroma", embedder=FallbackEmbeddingProvider())
    build_index(store)
    return store


@pytest.fixture()
def sample_log() -> str:
    lines = [
        "2026-08-05 09:12:04,512 INFO  enovia-connector pid=2231 svc=ENOVIAConnector msg=\"upload started\"",
        "2026-08-05 09:12:06,408 ERROR enovia-connector pid=2231 svc=ENOVIAConnector msg=\"Connection timeout while accessing ENOVIA\"",
        "2026-08-05 09:12:09,120 ERROR enovia-connector pid=2231 svc=ENOVIAConnector msg=\"Connection timeout while accessing ENOVIA\"",
        "2026-08-05 09:12:18,900 INFO  enovia-connector pid=2231 svc=ENOVIAConnector msg=\"retry exhausted\"",
        "2026-08-05 09:12:20,011 ERROR pol-connector pid=2231 svc=PLMOrchestrator msg=\"Check-in transaction aborted\"",
    ]
    return "\n".join(lines)


def incident_payload() -> dict:
    from plm_commander.config import settings
    import json

    path = settings.incident_dir / "INC0012345.json"
    return json.loads(path.read_text(encoding="utf-8"))