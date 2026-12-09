"""Incident Verification & Decision view.

Shows the post-automation health-check result and the resolution decision:
resolved (green) or requires escalation (red) with the recommended team,
reason and next action.
"""

from __future__ import annotations

import streamlit as st

from ui.common import active_result, get_backend_incident, render_header, render_kpi


def render() -> None:
    render_header()
    res = active_result()
    if not res:
        st.info("Run an analysis first.")
        return

    ver = res.verification
    if not ver:
        st.info("No verification step recorded for this incident.")
        return

    st.markdown("### Incident Verification")
    st.markdown('<div class="kpi-row">', unsafe_allow_html=True)
    cols = st.columns(4)
    with cols[0]:
        render_kpi("Health Check", ver.health_check, "ok" if ver.is_resolved else "err")
    with cols[1]:
        render_kpi("Service Status", ver.service_status, "ok" if ver.is_resolved else "err")
    with cols[2]:
        render_kpi("Incident Status", ver.incident_status, "ok" if ver.is_resolved else "warn")
    with cols[3]:
        render_kpi("Resolution Confidence", f"{ver.resolution_confidence:.0%}", "acc")
    st.markdown("</div>", unsafe_allow_html=True)

    st.markdown(f'<div class="blockquote">{ver.detail}</div>', unsafe_allow_html=True)

    incident = get_backend_incident(res.incident.number)
    if incident:
        sync_ok = (
            incident.ai_analysis
            and incident.ai_analysis.get("verification")
            and incident.ai_analysis["verification"].get("is_resolved")
            == ver.is_resolved
        )
        st.markdown("### ServiceNow Synchronization")
        st.caption(
            "Synchronized"
            if sync_ok
            else "Pending or unavailable - the shared backend is authoritative."
        )
        st.json(
            {
                "incident_state": incident.state.value,
                "lifecycle_status": incident.lifecycle_status,
                "approval_status": (
                    incident.approval.status.value if incident.approval else "none"
                ),
                "remediation_status": (
                    incident.remediation.status if incident.remediation else "none"
                ),
            }
        )

    if ver.is_resolved:
        st.success("🟢 Incident Successfully Resolved")
    else:
        st.error("🔴 Incident Requires Escalation")
        esc = res.escalation
        if esc:
            st.markdown("### Escalation Details")
            st.markdown(
                f'<div class="panel"><h3>Recommended Team '
                f'<span class="tag" style="background:var(--err)">{esc.recommended_team}</span></h3></div>',
                unsafe_allow_html=True,
            )
            st.markdown(
                f'<div class="panel"><h3>Reason for Escalation</h3>'
                f'<div class="log-line">{esc.reason}</div></div>',
                unsafe_allow_html=True,
            )
            st.markdown(
                f'<div class="panel"><h3>Next Action</h3>'
                f'<div class="log-line">{esc.next_action}</div></div>',
                unsafe_allow_html=True,
            )
