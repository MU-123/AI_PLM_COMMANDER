"""SupportPilot configuration and environment status."""

from __future__ import annotations

import streamlit as st

from plm_commander.config import settings
from ui.common import render_header


def _table(rows: list[tuple[str, str]]) -> None:
    html = ['<div class="settings-grid">']
    for label, value in rows:
        html.append(
            f'<div class="settings-item"><div class="settings-key">{label}</div>'
            f'<div class="settings-value">{value}</div></div>'
        )
    html.append("</div>")
    st.markdown("".join(html), unsafe_allow_html=True)


def render() -> None:
    render_header()
    st.markdown("### Application Settings")
    st.caption(
        "Runtime values are read from PLM_ environment variables and .env. "
        "Secrets are never displayed."
    )

    st.markdown("#### OpenAI and Reasoning")
    st.info(
        "The current build uses the deterministic offline reasoning provider. "
        "No OpenAI API key is stored or exposed by this application."
    )
    _table([
        ("Reasoning backend", settings.reasoning_backend),
        ("Provider mode", "Deterministic evidence summarization"),
        ("OpenAI API key", "Not configured"),
        ("OpenAI model", "Not configured"),
    ])

    st.markdown("#### RAG Configuration")
    _table([
        ("Embedding backend", settings.embedding_backend),
        ("Chunk size", str(settings.chunk_size)),
        ("Chunk overlap", str(settings.chunk_overlap)),
        ("Top K", str(settings.top_k)),
        ("Similarity threshold", f"{settings.knowledge_similarity_threshold:.2f}"),
        ("Knowledge index version", str(settings.knowledge_index_version)),
    ])

    st.markdown("#### Automation and ServiceNow")
    _table([
        ("Automation enabled", "Yes" if settings.automation_enabled else "No"),
        ("Mock ServiceNow patch-back", "Yes" if settings.auto_patch_servicenow else "No"),
        ("MCP enabled", "Yes" if settings.mcp_enabled else "No"),
        ("MCP approval required", "Yes" if settings.mcp_approval_required else "No"),
    ])

    st.markdown("#### MCP Connection")
    _table([
        ("Server command", settings.mcp_server_command),
        ("Timeout", f"{settings.mcp_timeout_seconds:.1f}s"),
        ("Retry attempts", str(settings.mcp_retry_attempts)),
        ("Retry delay", f"{settings.mcp_retry_delay_seconds:.1f}s"),
    ])

    st.markdown("#### Application Paths")
    _table([
        ("Project directory", str(settings.project_dir)),
        ("Data directory", str(settings.data_dir)),
        ("Incident directory", str(settings.incident_dir)),
        ("ChromaDB directory", str(settings.chroma_path)),
        ("Log level", settings.log_level),
    ])

    st.caption(
        "To enable local MCP servers, set PLM_MCP_ENABLED=true in the environment "
        "or .env and restart SupportPilot."
    )
