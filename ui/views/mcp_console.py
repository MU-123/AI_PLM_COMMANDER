"""Enterprise MCP operations console for the local synthetic services."""

from __future__ import annotations

import asyncio
import json
import re
import time
from datetime import date, datetime
from typing import Any

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from loguru import logger

from plm_commander.config import settings
from plm_commander.mcp.manager import MCPManager
from plm_commander.mcp.stdio import build_server_parameters
from plm_commander.models import MCPServerStatus
from plm_commander.servicenow.mock_service_now import MockServiceNow
from plm_commander.servicenow.seed import seed
from plm_commander.services.synthetic_data import SyntheticDataStore
from ui.common import render_header, render_kpi

__all__ = ["render", "_status_rows"]

SERVER_LABELS = {
    "servicenow": "ServiceNow MCP",
    "knowledge": "Knowledge MCP",
    "plm_operations": "PLM Operations MCP",
}
SERVER_NAMES = tuple(SERVER_LABELS)

READ_ONLY_TOOLS = {
    "servicenow": {
        "get_incident",
        "list_incidents",
        "get_incident_history",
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
        "get_synthetic_jira_issue",
        "get_synthetic_jira_history",
        "get_synthetic_teams_messages",
        "get_monitoring_diagnostics",
    },
}
RESTRICTED_TOOLS = {
    ("servicenow", "submit_approval"),
    ("plm_operations", "execute_mock_remediation"),
}
AGENT_NAMES = (
    "Commander Agent",
    "Incident Analysis Agent",
    "Log Analysis Agent",
    "Knowledge RAG Agent",
    "Root Cause Agent",
    "Resolution Agent",
    "Automation Agent",
    "Verification Agent",
    "Report Generation Agent",
)

# These bindings reflect manager.invoke call sites in commander.py and
# knowledge_rag.py. Other agents currently consume results without invoking MCP.
AGENT_TOOL_BINDINGS: dict[str, dict[str, tuple[str, ...]]] = {
    "Commander Agent": {
        "servicenow": (
            "get_incident",
            "update_incident",
            "add_work_notes",
            "update_incident_state",
            "submit_approval",
        ),
        "plm_operations": (
            "get_monitoring_diagnostics",
            "create_synthetic_jira_issue",
            "assign_synthetic_jira_issue",
            "add_synthetic_jira_comment",
            "send_synthetic_incident_notification",
            "generate_synthetic_escalation_notification",
        ),
    },
    "Log Analysis Agent": {
        "plm_operations": ("analyze_application_logs",),
    },
    "Knowledge RAG Agent": {
        "knowledge": ("search_knowledge",),
    },
    "Automation Agent": {
        "plm_operations": ("execute_mock_remediation",),
    },
}
ORCHESTRATED_SERVERS = {"Commander Agent": {"knowledge"}}


def _tool_categories(server: str, tool: str) -> list[str]:
    if tool in READ_ONLY_TOOLS.get(server, set()):
        return ["Read-only"]
    categories = ["Write operation", "Approval required"]
    if (
        (server, tool) in RESTRICTED_TOOLS
        or tool.startswith(("create_", "update_", "assign_", "execute_"))
    ):
        categories.append("Restricted")
    return categories


def _disabled_statuses() -> list[MCPServerStatus]:
    return [
        MCPServerStatus(name=name, status="disabled")
        for name in SERVER_NAMES
    ]


def _local_manager() -> MCPManager:
    return MCPManager(
        server_parameters={
            name: build_server_parameters(name)
            for name in SERVER_NAMES
        }
    )


def _load_server_inventory() -> tuple[list[MCPServerStatus], dict[str, list[dict]]]:
    async def collect() -> tuple[list[MCPServerStatus], dict[str, list[dict]]]:
        async with _local_manager() as manager:
            statuses = [
                status.model_copy(deep=True)
                for status in manager.statuses
            ]
            tools = {
                server: [
                    tool.model_dump(mode="json")
                    for tool in definitions
                ]
                for server, definitions in manager.tools.items()
            }
        return statuses, tools

    return asyncio.run(collect())


def _refresh_connections() -> None:
    if not settings.mcp_enabled:
        st.session_state["mcp_statuses"] = _disabled_statuses()
        st.session_state["mcp_tools"] = {}
        st.session_state["mcp_inventory_loaded"] = True
        return
    try:
        with st.spinner("Connecting to local MCP servers and discovering tools..."):
            statuses, tools = _load_server_inventory()
        st.session_state["mcp_statuses"] = statuses
        st.session_state["mcp_tools"] = tools
        st.session_state["mcp_inventory_loaded"] = True
        failures = [
            status for status in statuses if status.status != "connected"
        ]
        if failures:
            st.warning(
                "Some local MCP servers could not be reached. Their errors are "
                "shown in the server explorer; available servers remain usable."
            )
        else:
            st.success("All local MCP servers connected and tools were discovered.")
    except Exception as exc:
        logger.exception("MCP console discovery failed")
        st.error(f"Could not discover local MCP servers: {exc}")


def _status_value(status: Any, field: str, default: Any = None) -> Any:
    if isinstance(status, dict):
        return status.get(field, default)
    return getattr(status, field, default)


def _display_status(status: str) -> str:
    if status in {"failed", "error"}:
        return "Error"
    return status.replace("_", " ").capitalize()


def _status_rows(statuses: list[Any]) -> list[dict[str, Any]]:
    rows = []
    for status in statuses:
        timestamp = _status_value(status, "last_successful_connection")
        timestamp_text = (
            timestamp.isoformat()
            if hasattr(timestamp, "isoformat")
            else str(timestamp) if timestamp is not None else "-"
        )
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


def _incident_number(*values: Any) -> str:
    pattern = re.compile(r"\bINC[\w-]+\b", re.IGNORECASE)

    def find(value: Any) -> str:
        if isinstance(value, dict):
            for key in ("incident_number", "number", "incident"):
                found = find(value.get(key))
                if found:
                    return found
            for item in value.values():
                found = find(item)
                if found:
                    return found
        elif isinstance(value, (list, tuple)):
            for item in value:
                found = find(item)
                if found:
                    return found
        elif isinstance(value, str):
            match = pattern.search(value)
            if match:
                return match.group(0).upper()
        return ""

    for value in values:
        found = find(value)
        if found:
            return found
    return ""


def _record_agent(record: dict[str, Any]) -> str:
    agent = str(record.get("agent") or "").strip()
    return agent or "Legacy / Unattributed"


def _execution_rows(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "Timestamp": str(record.get("timestamp", "")),
            "Incident ID": _incident_number(
                record.get("arguments"),
                record.get("result"),
                record.get("error"),
            ) or "—",
            "Agent": _record_agent(record),
            "MCP Server": SERVER_LABELS.get(
                str(record.get("server", "")),
                str(record.get("server", "unknown")),
            ),
            "Tool": str(record.get("tool", "unknown")),
            "Execution Duration (ms)": round(
                float(record.get("duration_ms") or 0), 2
            ),
            "Status": "Success" if record.get("success") else "Failure",
            "Execution ID": record.get("id"),
        }
        for record in records
    ]


def _overview_values(
    statuses: list[Any],
    tools: dict[str, list[dict]],
    summary: dict[str, Any] | None,
    executions: list[dict[str, Any]] | None,
) -> list[tuple[str, str, str]]:
    connected = sum(
        _status_value(status, "status") == "connected"
        for status in statuses
    )
    values = [
        ("Connected MCP servers", f"{connected}/{len(SERVER_NAMES)}", "ok"),
        (
            "Available tools",
            str(sum(len(server_tools) for server_tools in tools.values())),
            "acc",
        ),
    ]
    if summary is None or executions is None:
        values.extend(
            (label, "Unavailable", "warn")
            for label in (
                "Successful tool calls",
                "Failed tool calls",
                "Total executions",
                "Average latency",
            )
        )
    else:
        durations = [float(row.get("duration_ms") or 0) for row in executions]
        avg_latency = (
            f"{sum(durations) / len(durations):.1f} ms"
            if durations else "—"
        )
        values.extend(
            [
                ("Successful tool calls", str(summary["successful"]), "ok"),
                (
                    "Failed tool calls",
                    str(summary["failed"]),
                    "warn" if summary["failed"] else "acc",
                ),
                ("Total executions", str(summary["total"]), "acc"),
                ("Average latency", avg_latency, "acc"),
            ]
        )
    return values


def _latest_success(
    server: str,
    executions: list[dict[str, Any]],
) -> dict[str, Any] | None:
    matches = [
        row for row in executions
        if row.get("server") == server and row.get("success")
    ]
    if not matches:
        return None
    return max(matches, key=lambda row: str(row.get("timestamp", "")))


def _render_overview(
    statuses: list[Any],
    tools: dict[str, list[dict]],
    summary: dict[str, Any] | None,
    executions: list[dict[str, Any]] | None,
) -> None:
    st.markdown("### MCP Overview")
    st.caption(
        "Live server/tool discovery and persisted SQLite invocation records. "
        "Metrics are not seeded or hardcoded."
    )
    metrics = _overview_values(statuses, tools, summary, executions)
    for start in range(0, len(metrics), 3):
        columns = st.columns(3)
        for column, (label, value, tone) in zip(
            columns, metrics[start:start + 3]
        ):
            with column:
                render_kpi(label, value, tone)


def _render_server_explorer(
    statuses: list[Any],
    tools_by_server: dict[str, list[dict]],
    executions: list[dict[str, Any]],
) -> None:
    st.markdown("### MCP Server Explorer")
    search_col, category_col = st.columns([2, 1])
    with search_col:
        search = st.text_input(
            "Search discovered tools",
            placeholder="Search names or descriptions",
            key="mcp_tool_search",
        ).strip().casefold()
    categories = (
        "Read-only",
        "Write operation",
        "Approval required",
        "Restricted",
    )
    with category_col:
        selected_categories = st.multiselect(
            "Tool categories",
            categories,
            default=list(categories),
            key="mcp_tool_categories",
        )

    status_by_name = {
        str(_status_value(status, "name", "")): status
        for status in statuses
    }
    for server in SERVER_NAMES:
        status = status_by_name.get(server)
        server_tools = tools_by_server.get(server, [])
        last_success = _latest_success(server, executions)
        status_name = (
            str(_status_value(status, "status", "disconnected"))
            if status else "disconnected"
        )
        title = (
            f"{SERVER_LABELS[server]} · {_display_status(status_name)} · "
            f"{len(server_tools)} discovered"
        )
        with st.expander(title, expanded=False):
            health_cols = st.columns(3)
            with health_cols[0]:
                st.metric(
                    "Server health",
                    (
                        "Healthy"
                        if status_name == "connected"
                        else _display_status(status_name)
                    ),
                )
            with health_cols[1]:
                st.metric("Discovered tools", len(server_tools))
            with health_cols[2]:
                st.metric(
                    "Last successful operation",
                    (
                        f"{last_success['tool']} · {last_success['timestamp']}"
                        if last_success else "No successful calls"
                    ),
                )
            error = _status_value(status, "error", "") if status else ""
            if error:
                st.error(str(error))
            if not server_tools:
                st.info(
                    "No tools were discovered in the latest connection check."
                )
                continue
            visible = []
            for tool in server_tools:
                name = str(tool.get("name", ""))
                description = str(tool.get("description", ""))
                tags = _tool_categories(server, name)
                if search and search not in f"{name} {description}".casefold():
                    continue
                if selected_categories and not set(tags).intersection(
                    selected_categories
                ):
                    continue
                visible.append((tool, tags))
            st.caption(f"Showing {len(visible)} of {len(server_tools)} tools.")
            if not visible:
                st.info("No tools match the current search and category filters.")
            for tool, tags in visible:
                name = str(tool.get("name", "unknown"))
                with st.expander(f"{name} · {' · '.join(tags)}"):
                    st.write(tool.get("description") or "No description provided.")
                    st.markdown("**Discovered input schema**")
                    st.code(
                        json.dumps(
                            tool.get("input_schema", {}),
                            indent=2,
                            ensure_ascii=False,
                        ),
                        language="json",
                    )


def _schema_controls(
    schema: dict[str, Any],
    key_prefix: str,
) -> tuple[dict[str, Any], list[str]]:
    properties = schema.get("properties")
    if not isinstance(properties, dict) or not properties:
        raw = st.text_area(
            "Arguments JSON",
            value="{}",
            key=f"{key_prefix}_raw_arguments",
            help="This tool schema has no top-level properties; provide a JSON object.",
        )
        try:
            parsed = json.loads(raw)
            if not isinstance(parsed, dict):
                return {}, ["Arguments must be a JSON object."]
            return parsed, []
        except json.JSONDecodeError as exc:
            return {}, [f"Invalid arguments JSON: {exc.msg}"]

    required = set(schema.get("required", []))
    arguments: dict[str, Any] = {}
    errors: list[str] = []
    for name, property_schema in properties.items():
        if not isinstance(property_schema, dict):
            property_schema = {}
        label = f"{name}{' *' if name in required else ''}"
        help_text = property_schema.get("description")
        default = property_schema.get("default")
        value_type = property_schema.get("type")
        if isinstance(value_type, list):
            value_type = next(
                (value for value in value_type if value != "null"),
                "string",
            )

        if "enum" in property_schema and isinstance(property_schema["enum"], list):
            options = property_schema["enum"]
            if name not in required:
                options = [None, *options]
            value = st.selectbox(
                label,
                options,
                format_func=lambda item: (
                    "— not supplied —" if item is None else str(item)
                ),
                help=help_text,
                key=f"{key_prefix}_{name}",
            )
            if value is not None:
                arguments[name] = value
        elif value_type == "boolean":
            value = st.checkbox(
                label,
                value=bool(default) if default is not None else False,
                help=help_text,
                key=f"{key_prefix}_{name}",
            )
            if name in required or default is not None or value:
                arguments[name] = value
        elif value_type in {"integer", "number"}:
            raw = st.text_input(
                label,
                value=str(default) if default is not None else "",
                help=help_text,
                key=f"{key_prefix}_{name}",
            ).strip()
            if raw:
                try:
                    arguments[name] = (
                        int(raw) if value_type == "integer" else float(raw)
                    )
                except ValueError:
                    errors.append(f"{name} must be a {value_type}.")
            elif name in required:
                errors.append(f"{name} is required.")
        elif value_type in {"object", "array"}:
            raw_default = (
                json.dumps(default, ensure_ascii=False)
                if default is not None else ""
            )
            raw = st.text_area(
                f"{label} (JSON)",
                value=raw_default,
                help=help_text,
                key=f"{key_prefix}_{name}",
            ).strip()
            if raw:
                try:
                    arguments[name] = json.loads(raw)
                except json.JSONDecodeError as exc:
                    errors.append(f"{name} contains invalid JSON: {exc.msg}")
            elif name in required:
                errors.append(f"{name} is required.")
        else:
            raw = st.text_input(
                label,
                value=str(default) if default is not None else "",
                help=help_text,
                key=f"{key_prefix}_{name}",
            )
            if raw or default is not None or name in required:
                arguments[name] = raw
            if name in required and not raw.strip():
                errors.append(f"{name} is required.")
    return arguments, errors


def _playground_gate_error(
    tool: str,
    categories: list[str],
    decision: str,
    approver: str,
    reason: str,
    typed_confirmation: str,
    arguments: dict[str, Any],
) -> str | None:
    if "Approval required" not in categories:
        return None
    if decision == "Pending":
        return "No approval decision was recorded; the tool was not invoked."
    if not approver or not reason:
        return "An approver name and decision reason are required."
    if (
        decision == "Approved"
        and "Restricted" in categories
        and typed_confirmation != tool
    ):
        return (
            "Restricted operation not invoked: the confirmation text must "
            "exactly match the tool name."
        )
    if (
        decision == "Approved"
        and tool == "execute_mock_remediation"
        and arguments.get("approved") is not True
    ):
        return (
            "Mock remediation requires both console approval and the tool's "
            "explicit approved=true argument."
        )
    return None


async def _invoke_local_tool(
    server: str,
    tool: str,
    arguments: dict[str, Any],
) -> Any:
    manager = _local_manager()
    try:
        status = await manager.connect(server)
        if status.status != "connected":
            raise RuntimeError(
                status.error or f"{SERVER_LABELS[server]} is not connected."
            )
        return await manager.invoke(
            server,
            tool,
            arguments,
            agent="MCP Console",
        )
    finally:
        await manager.close()


def _probe_arguments(
    schema: dict[str, Any],
    incident: Any,
) -> dict[str, Any] | None:
    properties = schema.get("properties", {})
    if not isinstance(properties, dict):
        return None
    available_values = {
        "incident_number": incident.number,
        "number": incident.number,
        "query": f"{incident.title} {incident.short_description}".strip(),
        "top_k": 1,
        "limit": 1,
    }
    required = schema.get("required", [])
    if not all(name in available_values for name in required):
        return None
    return {
        name: available_values[name]
        for name in required
    }


def _test_server_tools() -> list[dict[str, Any]]:
    incidents = MockServiceNow().list_incidents()
    if not incidents:
        incidents = seed()
    if not incidents:
        raise RuntimeError(
            "No local mock incident is available for read-only MCP probes."
        )
    incident = incidents[0]

    async def run() -> list[dict[str, Any]]:
        manager = _local_manager()
        results: list[dict[str, Any]] = []
        try:
            statuses = await manager.connect_all()
            status_by_server = {status.name: status for status in statuses}
            for server in SERVER_NAMES:
                status = status_by_server[server]
                if status.status != "connected":
                    results.append(
                        {
                            "server": server,
                            "tool": "—",
                            "success": False,
                            "duration_ms": 0.0,
                            "error": status.error or "Server is disconnected.",
                        }
                    )
                    continue
                probe = next(
                    (
                        (definition, arguments)
                        for definition in manager.tools.get(server, [])
                        if definition.name in READ_ONLY_TOOLS.get(server, set())
                        and (
                            arguments := _probe_arguments(
                                definition.input_schema,
                                incident,
                            )
                        ) is not None
                    ),
                    None,
                )
                if probe is None:
                    results.append(
                        {
                            "server": server,
                            "tool": "—",
                            "success": False,
                            "duration_ms": 0.0,
                            "error": "No schema-compatible read-only tool was discovered.",
                        }
                    )
                    continue
                definition, arguments = probe
                started = time.perf_counter()
                history_size = len(manager.history)
                try:
                    await manager.invoke(
                        server,
                        definition.name,
                        arguments,
                        agent="MCP Connection Test",
                    )
                    invocation = manager.history[-1]
                    results.append(
                        {
                            "server": server,
                            "tool": definition.name,
                            "success": True,
                            "duration_ms": invocation.duration_ms,
                            "error": "",
                        }
                    )
                except Exception as exc:
                    invocation = (
                        manager.history[-1]
                        if len(manager.history) > history_size else None
                    )
                    results.append(
                        {
                            "server": server,
                            "tool": definition.name,
                            "success": False,
                            "duration_ms": (
                                invocation.duration_ms
                                if invocation else
                                (time.perf_counter() - started) * 1000
                            ),
                            "error": str(exc),
                        }
                    )
        finally:
            await manager.close()
        return results

    return asyncio.run(run())


def _show_last_result() -> None:
    result = st.session_state.get("mcp_playground_result")
    if not result:
        return
    st.markdown("#### Latest Playground Execution")
    if result["status"] == "Rejected":
        st.info("Approval was rejected and no MCP tool was invoked.")
    elif result["status"] == "Success":
        st.success(
            f"{result['server']}/{result['tool']} completed in "
            f"{result['duration_ms']:.2f} ms."
        )
        st.json(result.get("result"))
    else:
        st.error(
            f"{result['server']}/{result['tool']} failed after "
            f"{result['duration_ms']:.2f} ms: {result['error']}"
        )


def _render_playground(
    statuses: list[Any],
    tools_by_server: dict[str, list[dict]],
    store: SyntheticDataStore | None,
) -> None:
    st.markdown("### MCP Tool Playground")
    connected = {
        str(_status_value(status, "name", ""))
        for status in statuses
        if _status_value(status, "status") == "connected"
    }
    playable_servers = [
        server for server in SERVER_NAMES
        if server in connected and tools_by_server.get(server)
    ]
    if not settings.mcp_enabled:
        st.info("Enable MCP orchestration to discover or invoke local tools.")
        return
    if not playable_servers:
        st.warning(
            "No connected server has discovered tools. Refresh connections "
            "before using the playground."
        )
        return

    server = st.selectbox(
        "MCP server",
        playable_servers,
        format_func=lambda name: SERVER_LABELS[name],
        key="mcp_playground_server",
    )
    server_tools = tools_by_server[server]
    tool_names = [str(tool["name"]) for tool in server_tools]
    tool_name = st.selectbox(
        "Available tool",
        tool_names,
        key=f"mcp_playground_tool_{server}",
    )
    definition = next(
        tool for tool in server_tools if tool["name"] == tool_name
    )
    schema = definition.get("input_schema", {})
    categories = _tool_categories(server, tool_name)
    write_operation = "Approval required" in categories
    st.caption(" · ".join(categories))
    st.write(definition.get("description") or "No description provided.")
    st.markdown("**Actual discovered input schema**")
    st.code(
        json.dumps(schema, indent=2, ensure_ascii=False),
        language="json",
    )

    form_key = f"mcp_playground_form_{server}_{tool_name}"
    with st.form(form_key, clear_on_submit=False):
        arguments, argument_errors = _schema_controls(
            schema,
            f"{server}_{tool_name}",
        )
        decision = "Approved"
        approver = ""
        reason = ""
        typed_confirmation = ""
        if write_operation:
            st.markdown("#### Approval gate")
            st.caption(
                "Approval is required for every write tool. The approver name "
                "is self-reported; this demo has no enterprise identity provider."
            )
            decision = st.radio(
                "Approval decision",
                ("Pending", "Approved", "Rejected"),
                index=0,
                horizontal=True,
                key=f"{form_key}_decision",
            )
            approver = st.text_input(
                "Approver name (self-reported)",
                key=f"{form_key}_approver",
            ).strip()
            reason = st.text_area(
                "Decision reason",
                key=f"{form_key}_reason",
            ).strip()
            if "Restricted" in categories:
                typed_confirmation = st.text_input(
                    f"Type {tool_name} to confirm this restricted operation",
                    key=f"{form_key}_typed_confirmation",
                )
        submitted = st.form_submit_button(
            "Execute actual MCP tool",
            type="primary",
            width="stretch",
        )

    if submitted:
        if argument_errors:
            st.error(" ".join(argument_errors))
        elif gate_error := _playground_gate_error(
            tool_name,
            categories,
            decision,
            approver,
            reason,
            typed_confirmation,
            arguments,
        ):
            st.warning(gate_error)
        else:
            incident_number = _incident_number(arguments)
            if write_operation:
                try:
                    if store is None:
                        raise RuntimeError("Approval audit store is unavailable.")
                    store.record_mcp_approval(
                        server=server,
                        tool=tool_name,
                        approved=decision == "Approved",
                        approver=approver,
                        reason=reason,
                        incident_number=incident_number,
                    )
                except Exception as exc:
                    logger.exception("Could not persist MCP approval decision")
                    st.error(
                        f"Approval decision was not persisted; tool not invoked: {exc}"
                    )
                    return
                if decision == "Rejected":
                    st.session_state["mcp_playground_result"] = {
                        "server": server,
                        "tool": tool_name,
                        "status": "Rejected",
                        "result": None,
                        "error": "",
                        "duration_ms": 0.0,
                    }
                    st.rerun()
                    return
            started = time.perf_counter()
            try:
                result = asyncio.run(
                    _invoke_local_tool(server, tool_name, arguments)
                )
                st.session_state["mcp_playground_result"] = {
                    "server": server,
                    "tool": tool_name,
                    "status": "Success",
                    "result": result,
                    "error": "",
                    "duration_ms": (time.perf_counter() - started) * 1000,
                }
            except Exception as exc:
                logger.exception(
                    "MCP playground call failed for {}/{}",
                    server,
                    tool_name,
                )
                st.session_state["mcp_playground_result"] = {
                    "server": server,
                    "tool": tool_name,
                    "status": "Failure",
                    "result": None,
                    "error": str(exc),
                    "duration_ms": (time.perf_counter() - started) * 1000,
                }
            st.rerun()
    _show_last_result()


def _mapping_rows(
    tools_by_server: dict[str, list[dict]],
    executions: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for agent in AGENT_NAMES:
        bindings = AGENT_TOOL_BINDINGS.get(agent, {})
        servers = set(bindings) | ORCHESTRATED_SERVERS.get(agent, set())
        if not servers:
            rows.append(
                {
                    "Agent": agent,
                    "MCP Server": "—",
                    "Source-wired tools": "No direct MCP call site",
                    "Discovered now": "—",
                    "Observed invocations": 0,
                    "Tools observed": "—",
                }
            )
            continue
        for server in sorted(servers):
            source_tools = set(bindings.get(server, ()))
            discovered = {
                str(tool["name"])
                for tool in tools_by_server.get(server, [])
            }
            records = [
                row for row in executions
                if row.get("server") == server
                and row.get("tool") in source_tools
                and _record_agent(row) == agent
            ]
            observed_tools = sorted({str(row["tool"]) for row in records})
            orchestrated_only = (
                agent == "Commander Agent"
                and server in ORCHESTRATED_SERVERS.get(agent, set())
                and not source_tools
            )
            rows.append(
                {
                    "Agent": agent,
                    "MCP Server": SERVER_LABELS[server],
                    "Source-wired tools": (
                        "Orchestrates Knowledge RAG"
                        if orchestrated_only else ", ".join(sorted(source_tools))
                    ) or "—",
                    "Discovered now": ", ".join(sorted(source_tools & discovered)) or "—",
                    "Observed invocations": len(records),
                    "Tools observed": ", ".join(observed_tools) or "—",
                }
            )
    return rows


def _render_agent_mapping(
    tools_by_server: dict[str, list[dict]],
    executions: list[dict[str, Any]],
) -> None:
    st.markdown("### Agent-to-MCP Mapping")
    st.caption(
        "Tool bindings are derived from MCP call sites in Commander and the "
        "Knowledge RAG agent. Observed counts come only from persisted calls; "
        "local agents without a direct MCP call path remain visible as such. "
        "Legacy records without caller metadata are excluded from agent counts."
    )
    rows = _mapping_rows(tools_by_server, executions)
    node_labels = list(AGENT_NAMES) + [
        f"{SERVER_LABELS[name]} · "
        f"{len(tools_by_server.get(name, []))} discovered"
        for name in SERVER_NAMES
    ]
    node_index = {label: index for index, label in enumerate(node_labels)}
    links: dict[str, list[Any]] = {
        "source": [],
        "target": [],
        "value": [],
        "color": [],
        "customdata": [],
    }
    for row in rows:
        server = next(
            (
                name for name, label in SERVER_LABELS.items()
                if label == row["MCP Server"]
            ),
            None,
        )
        if server is None:
            continue
        if row["Source-wired tools"] == "Orchestrates Knowledge RAG":
            source_tools: set[str] = set()
            records: list[dict[str, Any]] = []
        else:
            source_tools = set(
                AGENT_TOOL_BINDINGS.get(row["Agent"], {}).get(server, ())
            )
            records = [
                item for item in executions
                if item.get("server") == server
                and item.get("tool") in source_tools
                and _record_agent(item) == row["Agent"]
            ]
        discovered = {
            str(tool["name"]) for tool in tools_by_server.get(server, [])
        }
        if not source_tools and row["Source-wired tools"] != "Orchestrates Knowledge RAG":
            continue
        if row["Source-wired tools"] == "Orchestrates Knowledge RAG":
            color = "rgba(148,163,184,0.55)"
            hover = (
                "Orchestration path: Commander runs the Knowledge RAG agent. "
                "This is not counted as a direct tool invocation."
            )
        else:
            invoked_tools = sorted({str(item["tool"]) for item in records})
            color = (
                "rgba(34,211,238,0.85)"
                if records else "rgba(100,116,139,0.55)"
            )
            hover = (
                f"Source-wired tools: {', '.join(sorted(source_tools))}<br>"
                f"Discovered now: {', '.join(sorted(source_tools & discovered)) or 'none'}<br>"
                f"Observed calls: {len(records)}<br>"
                f"Tools observed: {', '.join(invoked_tools) or 'none'}"
            )
        server_label = next(
            label for label in node_labels if label.startswith(SERVER_LABELS[server])
        )
        links["source"].append(node_index[row["Agent"]])
        links["target"].append(node_index[server_label])
        links["value"].append(1)
        links["color"].append(color)
        links["customdata"].append(hover)

    figure = go.Figure(
        go.Sankey(
            arrangement="snap",
            node={
                "label": node_labels,
                "pad": 18,
                "thickness": 18,
                "line": {"color": "#334155", "width": 0.6},
                "color": (
                    ["#6366f1"] * len(AGENT_NAMES)
                    + ["#0891b2"] * len(SERVER_NAMES)
                ),
            },
            link={
                **links,
                "hovertemplate": "%{customdata}<extra></extra>",
            },
        )
    )
    figure.update_layout(
        height=520,
        margin={"l": 8, "r": 8, "t": 16, "b": 16},
        paper_bgcolor="rgba(0,0,0,0)",
        font={"color": "#e6edf7", "size": 12},
    )
    st.plotly_chart(figure, use_container_width=True)
    st.dataframe(
        pd.DataFrame(rows),
        width="stretch",
        hide_index=True,
    )


def _date_from_timestamp(value: Any) -> date:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).date()
    except (TypeError, ValueError):
        return date.today()


def _render_approval_audit(
    approvals: list[dict[str, Any]] | None,
) -> None:
    with st.expander("Approval decision audit", expanded=False):
        if approvals is None:
            st.error("Approval audit records are unavailable.")
        elif not approvals:
            st.caption("No console approval decisions have been recorded.")
        else:
            approval_rows = [
                {
                    "Timestamp": row.get("timestamp"),
                    "Incident ID": row.get("incident_number") or "—",
                    "MCP Tool": row.get("tool"),
                    "Decision": str(row.get("decision", "")).capitalize(),
                    "Approver": row.get("approver"),
                    "Reason": row.get("reason"),
                }
                for row in approvals
            ]
            st.dataframe(
                pd.DataFrame(approval_rows),
                width="stretch",
                hide_index=True,
            )


def _render_history(
    executions: list[dict[str, Any]] | None,
    approvals: list[dict[str, Any]] | None,
) -> None:
    st.markdown("### Execution History")
    if executions is None:
        st.error("Persistent MCP execution history is unavailable.")
        _render_approval_audit(approvals)
        return
    if not executions:
        st.info("No persisted MCP tool executions are recorded yet.")
        _render_approval_audit(approvals)
        return

    rows = _execution_rows(executions)
    dates = [_date_from_timestamp(row["Timestamp"]) for row in rows]
    min_date, max_date = min(dates), max(dates)
    with st.expander("Search and filter audit records", expanded=True):
        filter_cols = st.columns(2)
        with filter_cols[0]:
            search = st.text_input(
                "Search",
                placeholder="Tool, agent, incident, arguments, error",
                key="mcp_history_search",
            ).casefold()
        with filter_cols[1]:
            outcome = st.selectbox(
                "Outcome",
                ("All", "Success", "Failure"),
                key="mcp_history_outcome",
            )
        filter_cols = st.columns(2)
        with filter_cols[0]:
            servers = sorted(
                {row["MCP Server"] for row in rows}
            )
            server_filter = st.selectbox(
                "Server",
                ("All", *servers),
                key="mcp_history_server",
            )
        with filter_cols[1]:
            incident_filter = st.text_input(
                "Incident ID",
                placeholder="e.g. INC0012345",
                key="mcp_history_incident",
            ).strip().casefold()
        date_value = st.date_input(
            "Date range",
            value=(min_date, max_date),
            min_value=min_date,
            max_value=max_date,
            key="mcp_history_dates",
        )
    if isinstance(date_value, tuple) and len(date_value) == 2:
        start_date, end_date = date_value
    elif isinstance(date_value, date):
        start_date = end_date = date_value
    else:
        start_date, end_date = min_date, max_date

    record_by_id = {
        row.get("id"): row for row in executions
    }
    filtered: list[dict[str, Any]] = []
    for row in rows:
        record = record_by_id.get(row["Execution ID"], {})
        row_date = _date_from_timestamp(row["Timestamp"])
        if not start_date <= row_date <= end_date:
            continue
        if outcome != "All" and row["Status"] != outcome:
            continue
        if server_filter != "All" and row["MCP Server"] != server_filter:
            continue
        if incident_filter and incident_filter not in row["Incident ID"].casefold():
            continue
        searchable = " ".join(
            [
                str(row),
                json.dumps(record.get("arguments"), ensure_ascii=False, default=str),
                json.dumps(record.get("result"), ensure_ascii=False, default=str),
                str(record.get("error", "")),
            ]
        ).casefold()
        if search and search not in searchable:
            continue
        filtered.append(row)

    st.caption(f"Showing {len(filtered)} of {len(rows)} persisted executions.")
    display_rows = [
        {
            key: row[key]
            for key in (
                "Timestamp",
                "Incident ID",
                "Agent",
                "MCP Server",
                "Tool",
                "Execution Duration (ms)",
                "Status",
            )
        }
        for row in reversed(filtered)
    ]
    st.dataframe(
        pd.DataFrame(display_rows),
        width="stretch",
        hide_index=True,
    )
    if filtered:
        execution_ids = [
            row["Execution ID"] for row in reversed(filtered)
        ]
        selected_id = st.selectbox(
            "Inspect execution details",
            execution_ids,
            format_func=lambda value: (
                f"#{value} · {record_by_id[value]['server']}/"
                f"{record_by_id[value]['tool']}"
            ),
            key="mcp_history_detail_id",
        )
        selected = record_by_id[selected_id]
        st.json(
            {
                "timestamp": selected.get("timestamp"),
                "server": selected.get("server"),
                "tool": selected.get("tool"),
                "agent": _record_agent(selected),
                "success": selected.get("success"),
                "duration_ms": selected.get("duration_ms"),
                "arguments": selected.get("arguments"),
                "result": selected.get("result"),
                "error": selected.get("error"),
            }
        )

    _render_approval_audit(approvals)


def _render_security(
    tools_by_server: dict[str, list[dict]],
) -> None:
    st.markdown("### Security & Permissions")
    tool_items = [
        (server, str(tool.get("name", "")))
        for server, tools in tools_by_server.items()
        for tool in tools
    ]
    groups = {
        "Read-only tools": [
            f"{server}/{tool}" for server, tool in tool_items
            if "Read-only" in _tool_categories(server, tool)
        ],
        "Write operations": [
            f"{server}/{tool}" for server, tool in tool_items
            if "Write operation" in _tool_categories(server, tool)
        ],
        "Approval-required operations": [
            f"{server}/{tool}" for server, tool in tool_items
            if "Approval required" in _tool_categories(server, tool)
        ],
        "Restricted operations": [
            f"{server}/{tool}" for server, tool in tool_items
            if "Restricted" in _tool_categories(server, tool)
        ],
    }
    st.warning(
        "Every write operation requires a recorded approval in this console. "
        "Restricted operations also require typing the exact tool name. "
        "Approval names are self-reported; no enterprise identity provider is connected."
    )
    columns = st.columns(2)
    for index, (category, names) in enumerate(groups.items()):
        with columns[index % 2]:
            with st.expander(f"{category} · {len(names)}", expanded=False):
                st.write(", ".join(names) if names else "None discovered.")
    if ("plm_operations", "execute_mock_remediation") in [
        (server, tool) for server, tool in tool_items
    ]:
        st.caption(
            "Mock remediation is additionally rejected by the server unless its "
            "actual tool argument contains approved=true."
        )


def _render_integrations(
    summary: dict[str, Any] | None,
    service_now_ready: bool,
) -> None:
    st.markdown("### Synthetic Enterprise Integrations")
    st.caption(
        "All integrations below are local mock or synthetic data stores. "
        "No external ServiceNow, Jira, Teams, or monitoring account is connected."
    )
    counts = summary.get("integrations", {}) if summary else {}
    integrations = [
        (
            "Mock ServiceNow",
            "Local incident store",
            "Operational" if service_now_ready else "Unavailable",
            f"{counts.get('incidents', '—')} incidents",
        ),
        (
            "Synthetic Jira",
            "Local synthetic issue tracker",
            "Synthetic",
            f"{counts.get('jira_issues', '—')} issues",
        ),
        (
            "Synthetic Teams",
            "Local synthetic channels and messages",
            "Synthetic",
            f"{counts.get('teams_channels', '—')} channels · "
            f"{counts.get('teams_messages', '—')} messages",
        ),
        (
            "Mock PLM Monitoring",
            "Local synthetic metrics and events",
            "Synthetic",
            f"{counts.get('monitoring_metrics', '—')} metrics · "
            f"{counts.get('monitoring_events', '—')} events",
        ),
    ]
    for start in range(0, len(integrations), 2):
        columns = st.columns(2)
        for column, (name, description, status, detail) in zip(
            columns, integrations[start:start + 2]
        ):
            with column:
                with st.container(border=True):
                    st.markdown(f"**{name}**")
                    st.caption(description)
                    st.write(status)
                    st.caption(detail)


def _render_reset(store: SyntheticDataStore | None) -> None:
    with st.expander("Synthetic data maintenance", expanded=False):
        st.warning(
            "This clears synthetic integration records, MCP execution history, "
            "approval audit records, and restores seeded mock incidents."
        )
        if store is None:
            st.error("Synthetic data store is unavailable; reset is disabled.")
            return
        with st.form("mcp_synthetic_reset_form"):
            confirm = st.checkbox(
                "I understand this permanently resets local demo records.",
                key="mcp_reset_confirm",
            )
            submitted = st.form_submit_button(
                "Reset synthetic demo data",
                type="secondary",
            )
        if submitted:
            if not confirm:
                st.warning("Check the confirmation box before resetting data.")
                return
            try:
                service_now = MockServiceNow()
                incidents = seed(service_now)
                store.reset()
                store.seed_incidents(
                    [incident.model_dump(mode="json") for incident in incidents]
                )
                st.session_state.pop("mcp_statuses", None)
                st.session_state.pop("mcp_tools", None)
                st.session_state["mcp_inventory_loaded"] = False
                st.success(f"Restored {len(incidents)} seeded mock incidents.")
            except Exception as exc:
                logger.exception("Synthetic demo reset failed")
                st.error(f"Could not reset synthetic demo data: {exc}")


def render() -> None:
    render_header()
    st.title("MCP Operations Console")
    st.caption(
        "Discover, govern, invoke, and audit the local stdio MCP servers used by SupportPilot."
    )
    if not settings.mcp_enabled:
        st.info(
            "MCP orchestration is disabled. Set PLM_MCP_ENABLED=true in the "
            "local environment or Streamlit secrets, then restart the app."
        )

    refresh_col, test_col, connection_col = st.columns([1, 1, 2])
    with refresh_col:
        refresh = st.button(
            "Refresh Connections",
            type="primary",
            width="stretch",
            disabled=not settings.mcp_enabled,
            key="mcp_refresh_connections",
        )
    with test_col:
        test_connections = st.button(
            "Test Connections",
            width="stretch",
            disabled=not settings.mcp_enabled,
            key="mcp_test_connections",
        )
    with connection_col:
        st.caption(
            "Connection status is verified by local stdio handshakes and live "
            "tool discovery. Failed servers remain visibly disconnected."
        )
    if refresh:
        _refresh_connections()
    elif test_connections:
        try:
            results = _test_server_tools()
            st.session_state["mcp_connection_test_results"] = results
            successes = sum(result["success"] for result in results)
            if successes == len(SERVER_NAMES):
                st.success(
                    "Read-only MCP probes succeeded on all three local servers; "
                    "each invocation was recorded."
                )
            else:
                st.warning(
                    f"{successes}/{len(SERVER_NAMES)} read-only probes succeeded. "
                    "Review individual errors below."
                )
            st.rerun()
        except Exception as exc:
            logger.exception("MCP read-only connection probes failed")
            st.error(f"Could not run MCP connection probes: {exc}")
    elif not st.session_state.get("mcp_inventory_loaded"):
        if settings.mcp_enabled:
            _refresh_connections()
        else:
            st.session_state["mcp_statuses"] = _disabled_statuses()
            st.session_state["mcp_tools"] = {}
            st.session_state["mcp_inventory_loaded"] = True

    test_results = st.session_state.get("mcp_connection_test_results", [])
    if test_results:
        st.markdown("#### Latest connection probe results")
        for result in test_results:
            if result["success"]:
                st.success(
                    f"{SERVER_LABELS[result['server']]} — "
                    f"{result['tool']} succeeded in "
                    f"{result['duration_ms']:.2f} ms."
                )
            else:
                st.error(
                    f"{SERVER_LABELS.get(result['server'], result['server'])} — "
                    f"{result['tool']}: {result['error']}"
                )

    statuses = st.session_state.get("mcp_statuses", _disabled_statuses())
    tools_by_server = st.session_state.get("mcp_tools", {})
    store: SyntheticDataStore | None = None
    summary: dict[str, Any] | None = None
    executions: list[dict[str, Any]] | None = None
    approvals: list[dict[str, Any]] | None = None
    service_now_ready = False
    try:
        store = SyntheticDataStore()
        summary = store.execution_summary()
        executions = store.mcp_executions()
        approvals = store.mcp_approval_decisions()
        service_now = MockServiceNow()
        incidents = service_now.list_incidents()
        if not incidents:
            incidents = seed(service_now)
        service_now_ready = True
        if summary["integrations"]["incidents"] == 0:
            store.seed_incidents(
                [incident.model_dump(mode="json") for incident in incidents]
            )
            summary = store.execution_summary()
    except Exception as exc:
        logger.exception("Could not read persistent MCP console data")
        st.error(f"Persistent MCP console data is unavailable: {exc}")

    _render_overview(statuses, tools_by_server, summary, executions)
    tabs = st.tabs(
        [
            "Server Explorer",
            "Tool Playground",
            "Agent Mapping",
            "Execution History",
            "Security & Permissions",
            "Synthetic Integrations",
        ]
    )
    with tabs[0]:
        _render_server_explorer(
            statuses,
            tools_by_server,
            executions or [],
        )
    with tabs[1]:
        _render_playground(statuses, tools_by_server, store)
    with tabs[2]:
        _render_agent_mapping(tools_by_server, executions or [])
    with tabs[3]:
        _render_history(executions, approvals)
    with tabs[4]:
        _render_security(tools_by_server)
    with tabs[5]:
        _render_integrations(summary, service_now_ready)
    _render_reset(store)
