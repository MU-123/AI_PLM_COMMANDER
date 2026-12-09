"""Configuration for local MCP server subprocesses."""

from __future__ import annotations

from mcp import StdioServerParameters

from plm_commander.config import settings

SERVER_MODULES = {
    "servicenow": "plm_commander.mcp_servers.servicenow_server",
    "knowledge": "plm_commander.mcp_servers.knowledge_server",
    "plm_operations": "plm_commander.mcp_servers.plm_operations_server",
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
            "PLM_EMBEDDING_BACKEND": settings.embedding_backend,
            "PLM_REASONING_BACKEND": settings.reasoning_backend,
        },
    )


def build_default_server_parameters() -> dict[str, StdioServerParameters]:
    return {name: build_server_parameters(name) for name in SERVER_MODULES}
