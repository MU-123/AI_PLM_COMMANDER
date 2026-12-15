"""Dashboards / Home view - a live operations center.

Every number here is read live from the shared Mock ServiceNow store and the
recorded AI run history. When an incident finishes the pipeline (in a worker
thread on the same store), navigating here or auto-refreshing shows the updated
counts immediately - no manual refresh needed.
"""

from __future__ import annotations

import time

import streamlit as st

from plm_commander.models import IncidentState, Severity
from plm_commander.services.analytics import _automation_metrics, mttr_per_incident
from ui.common import (
    completed_runs,
    get_incidents,
    get_run,
    render_header,
    set_page,
)

_PRIORITIES = list(Severity)

_ICONS = {
    "total": "🗂️", "open": "⏳", "active": "🔄", "resolved": "✅",
    "escalated": "🚨", "pending": "🧪", "mttr": "⏱️", "ai_rate": "🎯",
    "automation": "🤖",
}

_OPEN_STATES = {IncidentState.NEW, IncidentState.IN_PROGRESS, IncidentState.ASSESSED}
_ESCALATED_STATES = {IncidentState.PENDING_ESCALATION, IncidentState.ESCALATED}
_RESOLVED_STATES = {IncidentState.RESOLVED, IncidentState.CLOSED}


def _state_badge(state: IncidentState) -> str:
    if state in _RESOLVED_STATES:
        return f'<span class="badge ok">{state.value}</span>'
    if state in _ESCALATED_STATES:
        return f'<span class="badge warn">{state.value}</span>'
    if state == IncidentState.NEW:
        return f'<span class="badge info">{state.value}</span>'
    return f'<span class="badge info">{state.value}</span>'


def _outcome(inc) -> tuple[str, str]:
    if inc.state in _RESOLVED_STATES or inc.resolved_at:
        return "Resolved", "ok"
    if inc.state in _ESCALATED_STATES:
        return "Escalated", "warn"
    return "Pending", "dim"


def _kpi_cards(cards: list[tuple[str, str, str]]) -> None:
    html = ['<div class="ekpi-row">']
    for key, label, value in cards:
        html.append(
            f'<div class="ekpi"><div class="ekpi-icon">{_ICONS.get(key, "📊")}</div>'
            f'<div class="ekpi-label">{label}</div>'
            f'<div class="ekpi-value">{value}</div></div>'
        )
    html.append("</div>")
    st.markdown("".join(html), unsafe_allow_html=True)


def _recent_activity(incidents) -> None:
    rows = sorted(incidents, key=lambda i: i.updated_at, reverse=True)[:8]
    html = ['<div class="act-table">']
    html.append(
        '<div class="act-row act-head">'
        "<div>Incident</div><div>Current Status</div><div>Assigned Team</div>"
        "<div>Last Updated</div><div>Resolution Outcome</div></div>"
    )
    outcome_icon = {"Resolved": "✅", "Escalated": "⚠️", "Pending": "⏳"}
    for inc in rows:
        outcome, oc_cls = _outcome(inc)
        updated = inc.updated_at.strftime("%H:%M · %d %b %Y")
        html.append(
            '<div class="act-row">'
            f'<div class="act-num">{inc.number}</div>'
            f'<div>{_state_badge(inc.state)}</div>'
            f'<div class="act-team">{inc.assignment_group}</div>'
            f'<div class="act-time">{updated}</div>'
            f'<div class="act-out {oc_cls}">{outcome_icon.get(outcome, "•")} {outcome}</div>'
            "</div>"
        )
    html.append("</div>")
    st.markdown("".join(html), unsafe_allow_html=True)


def _critical_alerts(incidents) -> None:
    critical = [
        i
        for i in incidents
        if i.priority == Severity.P1
        or i.state in _ESCALATED_STATES
    ]
    st.markdown("### Critical Incident Alerts")
    if not critical:
        st.success("No critical or escalated incidents require immediate attention.")
        return
    for inc in sorted(critical, key=lambda i: i.updated_at, reverse=True)[:5]:
        st.warning(
            f"{inc.number} · {inc.priority.value} · {inc.state.value} · "
            f"{inc.short_description or inc.title}"
        )


def _recent_executions(results: list) -> None:
    st.markdown("### Recent AI Executions")
    if not results:
        st.caption("No completed AI executions have been recorded.")
        return
    rows = []
    for result in sorted(results, key=lambda r: r.incident.updated_at, reverse=True)[:8]:
        verification = result.verification
        outcome = (
            "Resolved"
            if verification and verification.is_resolved
            else "Escalated"
        )
        rows.append({
            "Incident": result.incident.number,
            "Root Cause": result.root_cause.cause if result.root_cause else "Not available",
            "Confidence": (
                f"{result.root_cause.confidence:.0%}"
                if result.root_cause
                else "-"
            ),
            "Outcome": outcome,
        })
    st.dataframe(rows, use_container_width=True, hide_index=True)


def _notify_latest() -> None:
    run = get_run()
    if run is None or run.get("status") != "done":
        return
    res = run.get("result")
    number = run["number"]
    if res is None:
        return
    if number in st.session_state.get("_notified", []):
        return
    ver = res.verification
    if ver and ver.is_resolved:
        st.toast(f"✅ Incident {number} successfully resolved.")
        msg, kind = f"Incident {number} successfully resolved.", st.success
    else:
        team = res.escalation.recommended_team if res.escalation else "Support"
        st.toast(f"⚠ Incident {number} escalated to {team}.")
        msg, kind = f"Incident {number} escalated to {team}.", st.warning
    st.session_state.setdefault("_notified", []).append(number)
    kind(f"{'✅' if kind == st.success else '⚠️'} {msg}")
    if st.button("Open Verification", type="primary"):
        set_page("Incident Verification")


def render() -> None:
    render_header()

    # Live refresh: while an analysis is running, keep polling so KPIs tick
    # up as incidents complete (bounded to avoid blocking forever).
    run = get_run()
    if run and run.get("status") == "running":
        polls = st.session_state.get("_home_poll", 0) + 1
        st.session_state["_home_poll"] = polls
        if polls < 90:
            with st.spinner("Analysis in progress — dashboard updating live…"):
                time.sleep(0.6)
            st.rerun()

    incidents = get_incidents()
    results = completed_runs()

    total = len(incidents)
    open_ = sum(1 for i in incidents if i.state in _OPEN_STATES)
    active = sum(1 for i in incidents if i.state not in _RESOLVED_STATES)
    resolved = sum(1 for i in incidents if i.state in _RESOLVED_STATES or i.resolved_at)
    escalated = sum(1 for i in incidents if i.state in _ESCALATED_STATES)
    pending_ver = sum(1 for i in incidents if i.state in (IncidentState.IN_PROGRESS, IncidentState.ASSESSED))

    mttr_rows = mttr_per_incident(incidents)
    avg_mttr = sum(r["mttr_minutes"] for r in mttr_rows) / len(mttr_rows) if mttr_rows else 0.0

    analyzed = sum(1 for i in incidents if i.ai_analysis)
    ai_resolved = sum(1 for i in incidents if i.ai_analysis and i.state in _RESOLVED_STATES)
    ai_rate = ai_resolved / analyzed if analyzed else 0.0

    auto = _automation_metrics(results)

    _notify_latest()

    st.markdown(
        '<div class="panel" style="border-left:4px solid var(--acc);margin-bottom:0.6rem">'
        "<span style='color:var(--text-dim)'>Live operations center — every metric is read "
        "from the shared Mock ServiceNow store and AI run history, and updates the moment "
        "an incident finishes the pipeline.</span></div>",
        unsafe_allow_html=True,
    )

    _kpi_cards(
        [
            ("total", "Total Incidents", f"{total:,}"),
            ("open", "Open Incidents", f"{open_:,}"),
            ("active", "Active Incidents", f"{active:,}"),
            ("resolved", "Resolved Incidents", f"{resolved:,}"),
            ("escalated", "Escalated Incidents", f"{escalated:,}"),
            ("pending", "Pending Verification", f"{pending_ver:,}"),
            ("mttr", "Average MTTR", f"{avg_mttr:.0f}m"),
            ("ai_rate", "AI Resolution Rate", f"{ai_rate:.0%}"),
            ("automation", "Automation Success", f"{auto['success_rate']:.0%}"),
        ]
    )

    # Priority load
    prio_counts = {p.value: sum(1 for i in incidents if i.priority.value == p.value) for p in _PRIORITIES}
    html = ['<div class="ekpi-row">']
    prio_icon = {"P1": "🔴", "P2": "🟠", "P3": "🔵", "P4": "🟢"}
    for p in _PRIORITIES:
        c = prio_counts[p.value]
        share = c / total if total else 0.0
        html.append(
            f'<div class="ekpi"><div class="ekpi-icon">{prio_icon[p.value]}</div>'
            f'<div class="ekpi-label">Priority {p.value}</div>'
            f'<div class="ekpi-value">{c}</div>'
            f'<div class="ekpi-desc">{share:.0%} of queue</div></div>'
        )
    html.append("</div>")
    st.markdown("".join(html), unsafe_allow_html=True)

    st.markdown("### Recent Incident Activity")
    st.caption("Latest updates from the shared ServiceNow store")
    _recent_activity(incidents)

    _critical_alerts(incidents)
    _recent_executions(results)

    if st.button("Open Mock ServiceNow", type="primary"):
        set_page("ServiceNow (Mock)")
