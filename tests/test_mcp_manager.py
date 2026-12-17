"""MCP manager discovery, validation, invocation and failure tests."""

from __future__ import annotations

import asyncio
import sys
from types import SimpleNamespace

import pytest
from mcp import StdioServerParameters

from plm_commander.config import Settings, settings
from plm_commander.mcp.manager import (
    MCPArgumentError,
    MCPConnectionError,
    MCPManager,
    MCPToolError,
)
from plm_commander.mcp.stdio import SERVER_MODULES
from plm_commander.models import MCPServerStatus, MCPToolDefinition
from plm_commander.services.synthetic_data import SyntheticDataStore


def test_mcp_status_optional_timestamp_is_none_by_default():
    status = MCPServerStatus(name="knowledge", status="disconnected")

    assert status.last_successful_connection is None


def _server_parameters(tmp_path, module: str) -> StdioServerParameters:
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", module],
        cwd=settings.project_dir,
        env={
            "PYTHONPATH": str(settings.project_dir),
            "PLM_INCIDENT_DIR": str(tmp_path),
            "PLM_SYNTHETIC_DB_PATH": str(tmp_path / "synthetic.sqlite3"),
        },
    )


def test_mcp_development_default_and_env_file(monkeypatch):
    monkeypatch.delenv("PLM_MCP_ENABLED", raising=False)
    assert Settings(_env_file=None).mcp_enabled is False
    assert Settings(_env_file=".env.example").mcp_enabled is True

    monkeypatch.setenv("PLM_MCP_ENABLED", "false")
    assert Settings(_env_file=None).mcp_enabled is False


def test_manager_discovers_and_invokes_stdio_server(tmp_path):
    async def run():
        history_store = SyntheticDataStore(tmp_path / "synthetic.sqlite3")
        manager = MCPManager(
            server_parameters={
                "servicenow": _server_parameters(
                    tmp_path,
                    SERVER_MODULES["servicenow"],
                )
            },
            timeout_seconds=15,
            retry_attempts=0,
            history_store=history_store,
        )
        try:
            status = await manager.connect("servicenow")
            assert status.status == "connected"
            assert status.last_successful_connection is not None
            assert "get_incident" in status.tools

            payload = await manager.invoke(
                "servicenow",
                "update_incident",
                {
                    "incident": {
                        "number": "MCP100",
                        "title": "MCP test",
                        "priority": "P3",
                    }
                },
            )
            assert payload["number"] == "MCP100"
            assert manager.history[-1].success is True
            assert history_store.execution_summary()["successful"] == 1

            got = await manager.invoke(
                "servicenow",
                "get_incident",
                {"number": "MCP100"},
            )
            assert got["title"] == "MCP test"
            assert history_store.execution_summary()["successful"] == 2
        finally:
            await manager.close()

    asyncio.run(run())


def test_manager_rejects_invalid_arguments_and_unlisted_tools(tmp_path):
    async def run():
        manager = MCPManager(
            server_parameters={
                "servicenow": _server_parameters(
                    tmp_path,
                    SERVER_MODULES["servicenow"],
                )
            },
            timeout_seconds=15,
            retry_attempts=0,
        )
        try:
            await manager.connect("servicenow")
            with pytest.raises(MCPArgumentError):
                await manager.invoke("servicenow", "get_incident", {})
            with pytest.raises(MCPToolError):
                await manager.invoke("servicenow", "unknown_tool", {})
        finally:
            await manager.close()

    asyncio.run(run())


def test_manager_records_connection_failure():
    async def run():
        manager = MCPManager(
            server_parameters={
                "servicenow": StdioServerParameters(
                    command="definitely-not-an-executable",
                    args=[],
                )
            },
            timeout_seconds=1,
            retry_attempts=0,
        )
        statuses = await manager.connect_all()
        assert statuses[0].status == "failed"
        with pytest.raises(MCPConnectionError):
            await manager.connect("servicenow")

    asyncio.run(run())


class _SlowClient:
    async def call_tool(self, tool_name, arguments):
        await asyncio.sleep(1)


def test_manager_handles_invocation_timeout(tmp_path):
    async def run():
        history_store = SyntheticDataStore(tmp_path / "synthetic.sqlite3")
        manager = MCPManager(
            server_parameters={},
            allowed_tools={"fake": {"slow"}},
            timeout_seconds=0.01,
            retry_attempts=0,
            history_store=history_store,
        )
        manager._clients["fake"] = _SlowClient()
        manager._tools["fake"] = {
            "slow": MCPToolDefinition(
                server="fake",
                name="slow",
                input_schema={"type": "object"},
            )
        }
        with pytest.raises(MCPToolError, match="timed out"):
            await manager.invoke("fake", "slow", {})
        assert manager.history[-1].success is False
        assert history_store.execution_summary()["failed"] == 1

    asyncio.run(run())


def test_manager_retries_then_succeeds(tmp_path):
    class RetryClient:
        def __init__(self):
            self.calls = 0

        async def call_tool(self, tool_name, arguments):
            self.calls += 1
            if self.calls == 1:
                raise ConnectionError("temporary MCP failure")
            return SimpleNamespace(
                is_error=False,
                structured_content={"ok": True},
                content=[],
            )

    async def run():
        history_store = SyntheticDataStore(tmp_path / "synthetic.sqlite3")
        manager = MCPManager(
            server_parameters={},
            allowed_tools={"fake": {"retry"}},
            timeout_seconds=1,
            retry_attempts=1,
            retry_delay_seconds=0,
            history_store=history_store,
        )
        client = RetryClient()
        manager._clients["fake"] = client
        manager._tools["fake"] = {
            "retry": MCPToolDefinition(
                server="fake",
                name="retry",
                input_schema={"type": "object"},
            )
        }

        payload = await manager.invoke("fake", "retry", {})

        assert payload == {"ok": True}
        assert client.calls == 2
        assert manager.history[-1].success is True
        assert history_store.execution_summary()["successful"] == 1

    asyncio.run(run())
