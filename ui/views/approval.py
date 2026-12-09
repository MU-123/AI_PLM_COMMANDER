"""Human approval and remediation lifecycle view."""

from __future__ import annotations

import streamlit as st

from plm_commander.models import ApprovalStatus
from ui.common import (
    active_result,
    get_backend_incident,
    render_header,
    render_kpi,
    submit_approval,
)


def _approval_status(result, incident) -> str:
    decision = incident.approval or result.approval
    if decision:
        return decision.status.value
    return result.approval_status


def render() -> None:
    render_header()
    result = active_result()
    if not result:
        st.info("Run an analysis first.")
        return

    incident = get_backend_incident(result.incident.number)
    if incident is None:
        st.error("The incident is no longer available in the shared backend.")
        return

    status = _approval_status(result, incident)
    remediation = incident.remediation or result.remediation

    st.markdown("### Human Approval & Remediation")
    cols = st.columns(4)
    with cols[0]:
        render_kpi("Approval", status.replace("_", " ").title(), "warn" if status == "awaiting" else "acc")
    with cols[1]:
        render_kpi("Lifecycle", incident.lifecycle_status.replace("_", " ").title(), "acc")
    with cols[2]:
        render_kpi("Remediation", remediation.status.title() if remediation else "Not Executed", "ok" if remediation and remediation.status == "completed" else "warn")
    with cols[3]:
        render_kpi("Incident State", incident.state.value, "ok" if incident.state.value == "Resolved" else "warn")

    selected_action = (
        result.resolution.recommendations[0].action
        if result.resolution.recommendations
        else ""
    )
    if status == "awaiting":
        st.warning("Remediation is blocked until an engineer approves it.")
        st.markdown(
            f'<div class="blockquote"><b>Selected action:</b> {selected_action}</div>',
            unsafe_allow_html=True,
        )
        engineer = st.text_input("Engineer", key="approval_engineer")
        reason = st.text_area("Decision reason", key="approval_reason")
        approve_col, reject_col = st.columns(2)
        if approve_col.button("Approve & Execute Mock Remediation", type="primary"):
            updated = submit_approval(
                incident.number,
                approved=True,
                engineer=engineer,
                reason=reason,
            )
            st.session_state["result"] = updated
            st.rerun()
        if reject_col.button("Reject & Escalate"):
            updated = submit_approval(
                incident.number,
                approved=False,
                engineer=engineer,
                reason=reason,
            )
            st.session_state["result"] = updated
            st.rerun()
        return

    decision = incident.approval or result.approval
    if decision:
        st.markdown(
            f'<div class="panel"><h3>Decision '
            f'<span class="tag">{decision.status.value}</span></h3>'
            f'<div class="log-line">Engineer: {decision.engineer or "n/a"}</div>'
            f'<div class="log-line">Action: {decision.selected_action or "n/a"}</div>'
            f'<div class="log-line">Reason: {decision.reason or "n/a"}</div></div>',
            unsafe_allow_html=True,
        )

    if remediation:
        st.markdown("#### Remediation Execution")
        st.json(remediation.model_dump(mode="json"))
        if remediation.status == "failed":
            st.error(remediation.error or "Mock remediation failed.")
    elif status == ApprovalStatus.REJECTED.value:
        st.info("No remediation was executed because the engineer rejected it.")
