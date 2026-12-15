"""MCP server health, tool discovery and invocation history."""

from __future__ import annotations

import asyncio
from typing import Any

import streamlit as st
from loguru import logger

from plm_commander.config import settings
from plm_commander.mcp.manager import MCPManager
from plm_commander.models import MCPServerStatus, MCPToolInvocation
from ui.common import active_result, render_header, render_kpi

_SERVER_NAMES = ("servicenow", "knowledge", "plm_operations")
_TEST_TOOLS = {
    "servicenow": ("list_incidents", {}),
    "knowledge": (
        "search_knowledge",
        {
            "query": "MCP connection test",
            "incident_number": "INC0012345",
            "top_k": 1,
        },
    ),
    "plm_operations": (
        "get_plm_system_status",
        {"incident_number": "INC0012345"},
    ),
}


def _disabled_statuses() -> list[MCPServerStatus]:
    return [
        MCPServerStatus(name=name, status="disabled")
        for name in _SERVER_NAMES
    ]


def _load_server_statuses(
    test_tools: bool = False,
) -> tuple[list[MCPServerStatus], list[MCPToolInvocation]]:
    async def collect():
        async with MCPManager() as manager:
            statuses = [
                status.model_copy(deep=True)
                for status in manager.statuses
            ]
            history = list(manager.history)
            if test_tools:
                status_by_name = {status.name: status for status in statuses}
                for server_name, (tool_name, arguments) in _TEST_TOOLS.items():
                    status = status_by_name.get(server_name)
                    if status is None or status.status != "connected":
                        continue
                    try:
                        await manager.invoke(server_name, tool_name, arguments)
                    except Exception as exc:
                        status_by_name[server_name] = status.model_copy(
                            update={"status": "error", "error": str(exc)}
                        )
                statuses = [
                    status_by_name[name]
                    for name in _SERVER_NAMES
                    if name in status_by_name
                ]
                history = list(manager.history)
            return statuses, history

    return asyncio.run(collect())


def _refresh_connections(test_tools: bool = False) -> None:
    try:
        statuses, history = _load_server_statuses(test_tools=test_tools)
        st.session_state["mcp_statuses"] = statuses
        st.session_state["mcp_history"] = history
        if test_tools:
            st.success("MCP connection test completed. Review server status below.")
    except Exception as exc:
        logger.error("MCP dashboard health check failed: {}", exc)
        st.error(f"Could not check MCP server health: {exc}")


def _status_value(status: Any, field: str, default: Any = None) -> Any:
    if isinstance(status, dict):
        return status.get(field, default)
    return getattr(status, field, default)


def _display_status(status: str) -> str:
    if status == "failed":
        return "Error"
    return status.capitalize()


def _status_rows(statuses: list[Any]) -> list[dict[str, Any]]:
    rows = []
    for status in statuses:
        timestamp = _status_value(status, "last_successful_connection")
        if timestamp is None:
            timestamp_text = "-"
        elif hasattr(timestamp, "isoformat"):
            timestamp_text = timestamp.isoformat()
        else:
            timestamp_text = str(timestamp)
        tools = _status_value(status, "tools", [])
        rows.append(
            {
                "Server": _status_value(status, "name", "unknown"),
                "Status": _display_status(
                    _status_value(status, "status", "disconnected")
                ),
                "Tools": len(tools) if isinstance(tools, list) else 0,
                "Last successful connection": timestamp_text,
                "Error": _status_value(status, "error", "") or "-",
            }
        )
    return rows


def render() -> None:
    render_header()
    res = active_result()

    st.markdown("### MCP Operations")
    if not settings.mcp_enabled:
        st.info(
            "MCP orchestration is disabled. Set PLM_MCP_ENABLED=true in .env "
            "and restart Streamlit to use the local MCP servers."
        )

    refresh, test = st.columns(2)
    with refresh:
        if st.button("Refresh Connections", use_container_width=True):
            if settings.mcp_enabled:
                _refresh_connections()
            else:
                st.session_state["mcp_statuses"] = _disabled_statuses()
                st.session_state["mcp_history"] = []
    with test:
        if st.button("Test MCP Connection", use_container_width=True):
            if settings.mcp_enabled:
                _refresh_connections(test_tools=True)
            else:
                st.warning("MCP orchestration is disabled; enable it in .env first.")

    statuses = st.session_state.get("mcp_statuses")
    history = st.session_state.get("mcp_history")
    if statuses is None:
        if settings.mcp_enabled:
            statuses = res.mcp_statuses if res else []
            history = res.mcp_history if res else []
        else:
            statuses = _disabled_statuses()
            history = []

    if settings.mcp_enabled and not statuses:
        try:
            statuses, history = _load_server_statuses()
            st.session_state["mcp_statuses"] = statuses
            st.session_state["mcp_history"] = history
        except Exception as exc:
            logger.error("MCP dashboard health check failed: {}", exc)
            st.error(f"Could not check MCP server health: {exc}")

    cols = st.columns(3)
    with cols[0]:
        render_kpi("Servers", str(len(statuses)), "acc")
    with cols[1]:
        connected = sum(
            _status_value(status, "status") == "connected"
            for status in statuses
        )
        render_kpi("Connected", str(connected), "ok" if connected else "warn")
    with cols[2]:
        render_kpi("Tool calls", str(len(history)), "acc")

    st.markdown("#### Server Connection Status")
    st.dataframe(_status_rows(statuses), use_container_width=True, hide_index=True)

    error_statuses = [
        status
        for status in statuses
        if _status_value(status, "status") in {"failed", "error"}
    ]
    if error_statuses:
        st.warning(
            "Connection troubleshooting: confirm the .venv Python executable, "
            "PLM project paths, and MCP dependencies. Check the terminal logs "
            "for the server subprocess error."
        )

    for status in statuses:
        name = _status_value(status, "name", "unknown")
        tools = _status_value(status, "tools", [])
        tool_count = len(tools) if isinstance(tools, list) else 0
        with st.expander(f"{name} available tools ({tool_count})"):
            if tools:
                st.write(", ".join(tools))
            else:
                st.caption("No tools discovered.")

    st.markdown("#### Tool Invocation History")
    if not history:
        st.caption("No MCP tool invocations recorded.")
        return

    rows = [
        {
            "Server": invocation.server,
            "Tool": invocation.tool,
            "Success": "Yes" if invocation.success else "No",
            "Duration ms": invocation.duration_ms,
            "Error": invocation.error or "-",
        }
        for invocation in history
    ]
    st.dataframe(rows, use_container_width=True, hide_index=True)

    for invocation in reversed(history[-10:]):
        with st.expander(
            f"{invocation.server}/{invocation.tool} "
            f"{'success' if invocation.success else 'failed'}"
        ):
            st.json(invocation.arguments)
            st.json(invocation.result if invocation.success else invocation.error)
