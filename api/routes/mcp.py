"""MCP health and tool discovery endpoints."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException

from api.schemas import MCPHealthResponse, MCPToolsResponse
from plm_commander.config import settings
from plm_commander.mcp.manager import MCPManager

router = APIRouter(prefix="/api/mcp", tags=["mcp"])


async def invoke_mcp_tool(
    server_name: str,
    tool_name: str,
    arguments: dict,
) -> dict:
    """Invoke one allowlisted MCP tool using a fresh local manager."""
    async with MCPManager() as manager:
        status = manager._statuses.get(server_name)
        if status is None or status.status != "connected":
            error = status.error if status else "server was not configured"
            raise HTTPException(
                status_code=503,
                detail=f"MCP server {server_name} unavailable: {error}",
            )
        return await manager.invoke(
            server_name,
            tool_name,
            arguments,
            agent="MCP API",
        )


@router.get("/health", response_model=MCPHealthResponse)
def mcp_health():
    async def collect():
        async with MCPManager() as manager:
            return [
                status.model_dump(mode="json")
                for status in manager.statuses
            ]

    statuses = asyncio.run(collect())
    return {
        "enabled": settings.mcp_enabled,
        "servers": statuses,
    }


@router.get("/tools", response_model=MCPToolsResponse)
def mcp_tools():
    async def collect():
        async with MCPManager() as manager:
            return {
                server: [
                    definition.model_dump(mode="json")
                    for definition in definitions
                ]
                for server, definitions in manager.tools.items()
            }

    return {"servers": asyncio.run(collect())}
