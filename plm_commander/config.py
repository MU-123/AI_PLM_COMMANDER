"""Application configuration and settings.

Centralises configurable behaviour so the mock can be swapped for real
enterprise integrations without touching agent code.
"""

from __future__ import annotations

import sys
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Runtime settings for PLM Commander.

    Driven by environment variables / a .env file (prefix PLM_).
    """

    model_config = SettingsConfigDict(
        env_prefix="PLM_",
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- paths ---------------------------------------------------------
    project_dir: Path = BASE_DIR
    data_dir: Path = BASE_DIR / "data"
    incident_dir: Path = BASE_DIR / "data" / "incidents"
    log_path: Path = BASE_DIR / "data" / "logs" / "application.log"
    knowledge_dir: Path = BASE_DIR / "data" / "knowledge"
    chroma_path: Path = BASE_DIR / ".chromadb"
    synthetic_db_path: Path = (
        BASE_DIR / "data" / "integrations" / "synthetic.sqlite3"
    )

    # --- behaviour flags ----------------------------------------------
    # When True the Automation agent performs *simulated* remediation
    # actions. When False it only emits the exact commands for an
    # engineer to run (no execution against any system).
    automation_enabled: bool = True

    # Embedding backend: "real" -> Chroma ONNX MiniLM (all-MiniLM-L6-v2),
    # "fallback" -> deterministic hashing embedder (offline-safe).
    embedding_backend: str = "real"

    # RAG retrieval
    chunk_size: int = 512
    chunk_overlap: int = 64
    top_k: int = 5
    # Below this similarity a retrieved hit is treated as not relevant, and
    # the UI shows "No relevant document found" / low-confidence guidance.
    knowledge_similarity_threshold: float = 0.35
    # Bump when the knowledge-base layout/content changes so persistent
    # ChromaDB indexes are transparently rebuilt on next start.
    knowledge_index_version: int = 4

    # Reasoning backend. "mock" is deterministic and fully offline.
    reasoning_backend: str = "mock"

    # ServiceNow update behaviour
    auto_patch_servicenow: bool = True

    # Analytics seeds (mock, representative)
    num_seed_incidents: int = 12

    # Logging
    log_level: str = "INFO"

    # Local MCP server configuration. An absent setting is disabled; .env
    # example and deployment environment can explicitly enable it.
    mcp_server_command: str = sys.executable
    mcp_enabled: bool = False
    mcp_approval_required: bool = True
    mcp_timeout_seconds: float = 10.0
    mcp_retry_attempts: int = 2
    mcp_retry_delay_seconds: float = 0.2
    mcp_servicenow_url: str = ""
    mcp_knowledge_url: str = ""
    mcp_plm_operations_url: str = ""


settings = Settings()