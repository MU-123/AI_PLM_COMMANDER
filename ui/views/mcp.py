"""MCP server health, tool discovery and invocation history."""

from __future__ import annotations

import asyncio
from typing import Any

import streamlit as st
from loguru import logger

from plm_commander.config import settings
from plm_commander.mcp.manager import MCPManager
from plm_commander.models import MCPServerStatus, MCPToolInvocation
from plm_commander.servicenow.mock_service_now import MockServiceNow
from plm_commander.servicenow.seed import seed
from plm_commander.services.synthetic_data import SyntheticDataStore
from ui.common import render_header, render_kpi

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
        "search_related_incidents",
        {"query": "", "limit": 1},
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
        st.session_state["mcp_tested"] = True
        if test_tools:
            if any(status.status != "connected" for status in statuses):
                st.warning(
                    "Connection tests finished with unavailable servers or failed "
                    "tool calls. Review the status and execution history below."
                )
            else:
                st.success(
                    "All MCP servers connected and their test tools executed."
                )
    except Exception as exc:
        logger.error("MCP dashboard health check failed: {}", exc)
        st.error(f"Could not check MCP server health: {exc}")


def _status_value(status: Any, field: str, default: Any = None) -> Any:
    if isinstance(status, dict):
        return status.get(field, default)
    return getattr(status, field, default)


def _display_status(status: str) -> str:
    if status in {"failed", "error"}:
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

    st.markdown("### Integration & MCP Operations")
    if not settings.mcp_enabled:
        st.info(
            "MCP orchestration is Disabled. Set PLM_MCP_ENABLED=true in .env "
            "and restart Streamlit to use the local MCP servers."
        )
    st.caption(
        "ServiceNow, Jira, Teams, and monitoring use local synthetic data only. "
        "Jira and Teams are simulations, not external connections."
    )

    refresh, test = st.columns(2)
    with refresh:
        if st.button("Refresh Status", width="stretch"):
            if settings.mcp_enabled:
                _refresh_connections()
            else:
                st.session_state["mcp_statuses"] = _disabled_statuses()
                st.session_state["mcp_history"] = []
    with test:
        if st.button("Test Connections", width="stretch"):
            if settings.mcp_enabled:
                _refresh_connections(test_tools=True)
            else:
                st.warning("MCP orchestration is disabled; enable it in .env first.")
    history_button, reset_button = st.columns(2)
    with history_button:
        show_history = st.button("View Tool History", width="stretch")
        if show_history:
            st.session_state["show_mcp_history"] = not st.session_state.get(
                "show_mcp_history", False
            )
    with reset_button:
        reset_requested = st.button(
            "Reset Synthetic Demo Data", width="stretch"
        )
        if reset_requested:
            st.session_state["confirm_synthetic_reset"] = True

    if st.session_state.get("confirm_synthetic_reset"):
        st.warning(
            "This restores the seeded ServiceNow incidents and clears synthetic "
            "Jira, Teams, monitoring, MCP execution, and audit records."
        )
        confirm, cancel = st.columns(2)
        with confirm:
            if st.button("Confirm Reset", type="primary"):
                try:
                    service_now = MockServiceNow()
                    incidents = seed(service_now)
                    store = SyntheticDataStore()
                    store.reset()
                    store.seed_incidents(
                        [incident.model_dump(mode="json") for incident in incidents]
                    )
                    st.session_state.pop("mcp_statuses", None)
                    st.session_state.pop("mcp_history", None)
                    st.session_state["confirm_synthetic_reset"] = False
                    st.success(f"Restored {len(incidents)} seeded incidents.")
                except Exception as exc:
                    logger.exception("Synthetic demo reset failed")
                    st.error(f"Could not reset synthetic demo data: {exc}")
        with cancel:
            if st.button("Cancel Reset"):
                st.session_state["confirm_synthetic_reset"] = False

    statuses = st.session_state.get("mcp_statuses")
    history = st.session_state.get("mcp_history")
    if statuses is None:
        if not settings.mcp_enabled:
            statuses = _disabled_statuses()
            history = []
        else:
            statuses = []
            history = []

    if settings.mcp_enabled and not statuses:
        try:
            statuses, history = _load_server_statuses()
            st.session_state["mcp_statuses"] = statuses
            st.session_state["mcp_history"] = history
        except Exception as exc:
            logger.error("MCP dashboard health check failed: {}", exc)
            st.error(f"Could not check MCP server health: {exc}")

    try:
        store = SyntheticDataStore()
        summary = store.execution_summary()
        service_now = MockServiceNow()
        incidents = service_now.list_incidents()
        if not incidents:
            incidents = seed(service_now)
        if summary["integrations"]["incidents"] == 0:
            store.seed_incidents(
                [incident.model_dump(mode="json") for incident in incidents]
            )
        integration_rows = [
            {"Integration": "ServiceNow", "Status": "Connected (local service operational)"},
            {"Integration": "Jira", "Status": "Simulated (synthetic integration)"},
            {"Integration": "Teams", "Status": "Simulated (synthetic integration)"},
            {"Integration": "Monitoring", "Status": "Simulated (synthetic integration)"},
        ]
    except Exception as exc:
        logger.error("Could not read synthetic integration status: {}", exc)
        summary = {
            "total": 0, "successful": 0, "failed": 0,
            "last_successful": None, "recent": [],
        }
        integration_rows = [
            {"Integration": name, "Status": "Error"}
            for name in ("ServiceNow", "Jira", "Teams", "Monitoring")
        ]

    connected = sum(
        _status_value(status, "status") == "connected" for status in statuses
    )
    cols = st.columns(4)
    with cols[0]:
        orchestration = (
            "Connected" if connected == len(_SERVER_NAMES)
            else "Error" if any(
                _status_value(status, "status") in {"failed", "error"}
                for status in statuses
            )
            else "Disabled" if not settings.mcp_enabled
            else "Disconnected"
        )
        render_kpi("MCP orchestration", orchestration, "ok" if orchestration == "Connected" else "warn")
    with cols[1]:
        render_kpi("Successful tool calls", str(summary["successful"]), "ok")
    with cols[2]:
        render_kpi("Failed tool calls", str(summary["failed"]), "warn" if summary["failed"] else "acc")
    with cols[3]:
        render_kpi("Total tool calls", str(summary["total"]), "acc")

    st.markdown("#### Synthetic Enterprise Integrations")
    st.dataframe(integration_rows, width="stretch", hide_index=True)

    st.markdown("#### Server Connection Status")
    st.dataframe(_status_rows(statuses), width="stretch", hide_index=True)

    error_statuses = [
        status
        for status in statuses
        if _status_value(status, "status") in {"failed", "error"}
    ]
    if error_statuses:
        st.warning(
            "One or more MCP servers are unavailable. Check the configured "
            "PLM_MCP_*_URL or local stdio process logs; failed servers are not "
            "reported as connected."
        )

    last_success = summary["last_successful"]
    st.markdown("#### Last Successful Operation")
    st.write(
        f"{last_success['server']}/{last_success['tool']} at "
        f"{last_success['created_at']}"
        if last_success else "No successful tool operation recorded."
    )

    st.markdown("#### Available Tools")
    for status in statuses:
        name = _status_value(status, "name", "unknown")
        tools = _status_value(status, "tools", [])
        with st.expander(f"{name} ({len(tools)} discovered)"):
            st.write(", ".join(tools) if tools else "No tools discovered.")

    if st.session_state.get("show_mcp_history"):
        st.markdown("#### Recent Execution History")
        if not summary["recent"]:
            st.caption("No MCP tool invocations recorded.")
        else:
            st.dataframe(summary["recent"], width="stretch", hide_index=True)
