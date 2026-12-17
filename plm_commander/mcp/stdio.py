"""Configuration for local MCP server subprocesses."""

from __future__ import annotations

from mcp import StdioServerParameters

from plm_commander.config import settings

SERVER_MODULES = {
    "servicenow": "plm_commander.mcp_servers.servicenow_server",
    "knowledge": "plm_commander.mcp_servers.knowledge_server",
    "plm_operations": "plm_commander.mcp_servers.plm_operations_server",
}
SERVER_URLS = {
    "servicenow": "mcp_servicenow_url",
    "knowledge": "mcp_knowledge_url",
    "plm_operations": "mcp_plm_operations_url",
}


def build_server_parameters(
    name: str,
    command: str | None = None,
) -> StdioServerParameters:
    """Build a safe stdio launch specification for a known local server."""
    module = SERVER_MODULES.get(name)
    if module is None:
        raise ValueError(f"Unknown local MCP server: {name}")
    return StdioServerParameters(
        command=command or settings.mcp_server_command,
        args=["-m", module],
        cwd=settings.project_dir,
        env={
            "PYTHONPATH": str(settings.project_dir),
            "PLM_DATA_DIR": str(settings.data_dir),
            "PLM_INCIDENT_DIR": str(settings.incident_dir),
            "PLM_KNOWLEDGE_DIR": str(settings.knowledge_dir),
            "PLM_CHROMA_PATH": str(settings.chroma_path),
            "PLM_SYNTHETIC_DB_PATH": str(settings.synthetic_db_path),
            "PLM_EMBEDDING_BACKEND": settings.embedding_backend,
            "PLM_REASONING_BACKEND": settings.reasoning_backend,
        },
    )


def build_default_server_parameters() -> dict[str, StdioServerParameters | str]:
    servers: dict[str, StdioServerParameters | str] = {}
    for name in SERVER_MODULES:
        url_setting = SERVER_URLS[name]
        url = getattr(settings, url_setting).strip()
        servers[name] = url or build_server_parameters(name)
    return servers
