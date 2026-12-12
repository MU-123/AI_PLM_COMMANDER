"""MCP server health, tool discovery and invocation history."""

from __future__ import annotations

import asyncio

import streamlit as st
from loguru import logger

from plm_commander.config import settings
from plm_commander.mcp.manager import MCPManager
from plm_commander.models import MCPServerStatus
from ui.common import active_result, render_header, render_kpi


def _load_server_statuses() -> list[MCPServerStatus]:
    async def collect():
        async with MCPManager() as manager:
            return [
                status.model_copy(deep=True)
                for status in manager.statuses
            ]

    return asyncio.run(collect())


def render() -> None:
    render_header()
    res = active_result()

    st.markdown("### MCP Operations")
    if not settings.mcp_enabled:
        st.info(
            "MCP orchestration is disabled. Set PLM_MCP_ENABLED=true to use "
            "the local ServiceNow, Knowledge and PLM Operations MCP servers."
        )

    statuses = res.mcp_statuses if res else []
    history = res.mcp_history if res else []
    if settings.mcp_enabled and not statuses:
        try:
            statuses = _load_server_statuses()
        except Exception as exc:
            logger.error("MCP dashboard health check failed: {}", exc)
            st.error(f"Could not check MCP server health: {exc}")

    cols = st.columns(3)
    with cols[0]:
        render_kpi("Servers", str(len(statuses)), "acc")
    with cols[1]:
        connected = sum(status.status == "connected" for status in statuses)
        render_kpi("Connected", str(connected), "ok" if connected else "warn")
    with cols[2]:
        render_kpi("Tool calls", str(len(history)), "acc")

    if statuses:
        st.markdown("#### Server Connection Status")
        rows = [
            {
                "Server": status.name,
                "Status": status.status,
                "Tools": len(status.tools),
                "Error": status.error or "-",
            }
            for status in statuses
        ]
        st.dataframe(rows, use_container_width=True, hide_index=True)

        for status in statuses:
            with st.expander(f"{status.name} available tools ({len(status.tools)})"):
                if status.tools:
                    st.write(", ".join(status.tools))
                else:
                    st.caption("No tools discovered.")

    st.markdown("#### Tool Invocation History")
    if not history:
        st.caption("No MCP tool invocations recorded for the active run.")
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
