"""MCP client manager for configured local servers."""

from __future__ import annotations

import asyncio
import time
from collections import deque
from contextlib import AsyncExitStack
from datetime import datetime, timezone
from typing import Any

from jsonschema import ValidationError, validate
from loguru import logger
from mcp import Client, StdioServerParameters

from plm_commander.config import settings
from plm_commander.mcp.stdio import build_default_server_parameters
from plm_commander.models import (
    MCPServerStatus,
    MCPToolDefinition,
    MCPToolInvocation,
)

DEFAULT_ALLOWED_TOOLS = {
    "servicenow": {
        "get_incident",
        "list_incidents",
        "update_incident",
        "add_work_notes",
        "assign_incident",
        "update_incident_state",
        "submit_approval",
    },
    "knowledge": {
        "search_knowledge",
        "retrieve_runbook",
        "search_historical_tickets",
        "search_sops",
        "get_document_metadata",
    },
    "plm_operations": {
        "analyze_application_logs",
        "get_plm_system_status",
        "search_related_incidents",
        "create_mock_jira_ticket",
        "send_mock_teams_notification",
        "execute_mock_remediation",
    },
}


class MCPManagerError(RuntimeError):
    """Base error for MCP manager failures."""


class MCPConnectionError(MCPManagerError):
    """Raised when a local MCP server cannot be connected."""


class MCPArgumentError(MCPManagerError):
    """Raised when tool arguments do not match the discovered schema."""


class MCPToolError(MCPManagerError):
    """Raised when an allowlisted MCP tool invocation fails."""


class MCPManager:
    """Connects to, discovers and invokes allowlisted local MCP tools."""

    def __init__(
        self,
        server_parameters: dict[str, StdioServerParameters] | None = None,
        allowed_tools: dict[str, set[str]] | None = None,
        timeout_seconds: float | None = None,
        retry_attempts: int | None = None,
        retry_delay_seconds: float | None = None,
    ) -> None:
        self._parameters = (
            server_parameters
            if server_parameters is not None
            else build_default_server_parameters()
        )
        self._allowed_tools = allowed_tools or DEFAULT_ALLOWED_TOOLS
        self.timeout_seconds = (
            timeout_seconds
            if timeout_seconds is not None
            else settings.mcp_timeout_seconds
        )
        self.retry_attempts = (
            retry_attempts
            if retry_attempts is not None
            else settings.mcp_retry_attempts
        )
        self.retry_delay_seconds = (
            retry_delay_seconds
            if retry_delay_seconds is not None
            else settings.mcp_retry_delay_seconds
        )
        self._exit_stack = AsyncExitStack()
        self._clients: dict[str, Client] = {}
        self._tools: dict[str, dict[str, MCPToolDefinition]] = {}
        self._statuses: dict[str, MCPServerStatus] = {
            name: MCPServerStatus(name=name) for name in self._parameters
        }
        self._history: deque[MCPToolInvocation] = deque(maxlen=500)

    @property
    def statuses(self) -> list[MCPServerStatus]:
        return list(self._statuses.values())

    @property
    def tools(self) -> dict[str, list[MCPToolDefinition]]:
        return {
            server: list(definitions.values())
            for server, definitions in self._tools.items()
        }

    @property
    def history(self) -> list[MCPToolInvocation]:
        return list(self._history)

    async def __aenter__(self) -> MCPManager:
        await self.connect_all()
        return self

    async def __aexit__(self, exc_type, exc_value, traceback) -> None:
        await self.close()

    async def connect_all(self) -> list[MCPServerStatus]:
        """Connect all configured servers without stopping at one failure."""
        for name in self._parameters:
            try:
                await self.connect(name)
            except MCPConnectionError as exc:
                logger.error("MCP server {} connection failed: {}", name, exc)
        return self.statuses

    async def connect(self, server_name: str) -> MCPServerStatus:
        if server_name not in self._parameters:
            raise MCPConnectionError(f"Unknown MCP server: {server_name}")
        if server_name in self._clients:
            return self._statuses[server_name]

        try:
            client = await asyncio.wait_for(
                self._exit_stack.enter_async_context(
                    Client(
                        self._parameters[server_name],
                        read_timeout_seconds=self.timeout_seconds,
                    )
                ),
                timeout=self.timeout_seconds,
            )
            tools = await asyncio.wait_for(
                client.list_tools(),
                timeout=self.timeout_seconds,
            )
        except Exception as exc:
            previous = self._statuses[server_name]
            status = MCPServerStatus(
                name=server_name,
                status="failed",
                error=str(exc),
                last_successful_connection=(
                    previous.last_successful_connection
                ),
            )
            self._statuses[server_name] = status
            raise MCPConnectionError(
                f"Could not connect to MCP server {server_name}: {exc}"
            ) from exc

        definitions = {
            tool.name: MCPToolDefinition(
                server=server_name,
                name=tool.name,
                description=tool.description or "",
                input_schema=tool.input_schema,
            )
            for tool in tools.tools
        }
        self._clients[server_name] = client
        self._tools[server_name] = definitions
        connected_at = datetime.now(timezone.utc)
        status = MCPServerStatus(
            name=server_name,
            status="connected",
            tools=sorted(definitions),
            last_successful_connection=connected_at,
        )
        self._statuses[server_name] = status
        return status

    def validate_tool_arguments(
        self,
        server_name: str,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> None:
        """Validate arguments against the discovered JSON schema."""
        definition = self._tools.get(server_name, {}).get(tool_name)
        if definition is None:
            raise MCPArgumentError(
                f"Tool {server_name}/{tool_name} is not discovered"
            )
        try:
            validate(arguments, definition.input_schema)
        except ValidationError as exc:
            raise MCPArgumentError(
                f"Invalid arguments for {server_name}/{tool_name}: {exc.message}"
            ) from exc

    async def invoke(
        self,
        server_name: str,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> Any:
        """Invoke one allowlisted tool with bounded retries and timeout."""
        allowed = self._allowed_tools.get(server_name, set())
        if tool_name not in allowed:
            raise MCPToolError(
                f"Tool {server_name}/{tool_name} is not allowlisted"
            )
        client = self._clients.get(server_name)
        if client is None:
            raise MCPConnectionError(
                f"MCP server {server_name} is not connected"
            )
        self.validate_tool_arguments(server_name, tool_name, arguments)

        last_error: Exception | None = None
        attempts = 1 + max(0, self.retry_attempts)
        for attempt in range(attempts):
            started = time.perf_counter()
            try:
                result = await asyncio.wait_for(
                    client.call_tool(tool_name, arguments),
                    timeout=self.timeout_seconds,
                )
                if result.is_error:
                    text = self._result_text(result)
                    raise MCPToolError(
                        f"{server_name}/{tool_name} failed: {text}"
                    )
                payload = result.structured_content
                if payload is None:
                    payload = self._result_text(result)
                if isinstance(payload, dict) and set(payload) == {"result"}:
                    payload = payload["result"]
                duration_ms = round((time.perf_counter() - started) * 1000, 2)
                self._history.append(
                    MCPToolInvocation(
                        server=server_name,
                        tool=tool_name,
                        arguments=arguments,
                        success=True,
                        result=payload,
                        duration_ms=duration_ms,
                    )
                )
                return payload
            except MCPToolError as exc:
                last_error = exc
                break
            except asyncio.TimeoutError as exc:
                last_error = MCPToolError(
                    f"{server_name}/{tool_name} timed out after "
                    f"{self.timeout_seconds:.1f}s"
                )
            except Exception as exc:
                last_error = MCPToolError(
                    f"{server_name}/{tool_name} invocation failed: {exc}"
                )
            if attempt + 1 < attempts:
                await asyncio.sleep(self.retry_delay_seconds)

        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        self._history.append(
            MCPToolInvocation(
                server=server_name,
                tool=tool_name,
                arguments=arguments,
                success=False,
                error=str(last_error),
                duration_ms=duration_ms,
            )
        )
        raise MCPToolError(str(last_error)) from last_error

    async def close(self) -> None:
        await self._exit_stack.aclose()
        self._clients.clear()
        for name, status in self._statuses.items():
            self._statuses[name] = MCPServerStatus(
                name=status.name,
                status="disconnected",
                tools=status.tools,
                last_successful_connection=status.last_successful_connection,
            )

    @staticmethod
    def _result_text(result: Any) -> str:
        blocks = getattr(result, "content", [])
        text = [
            getattr(block, "text", "")
            for block in blocks
            if getattr(block, "text", "")
        ]
        return "\n".join(text) or "MCP tool returned no text"
