"""Automation Status view."""

from __future__ import annotations

import streamlit as st

from ui.common import active_result, render_header
from ui.common import render_kpi


def render() -> None:
    render_header()
    res = active_result()
    if not res:
        st.info("Run an analysis first.")
        return
    auto = res.automation
    remediation = res.remediation

    st.markdown("### Automation Status")
    st.markdown(
        f'<div class="kpi-row">', unsafe_allow_html=True
    )
    cols = st.columns(4)
    with cols[0]:
        render_kpi("Mode", auto.mode, "acc")
    with cols[1]:
        render_kpi("Steps executed", str(len([s for s in auto.steps if s.result])), "ok")
    with cols[2]:
        render_kpi("Total steps", str(len(auto.steps)), "warn")
    with cols[3]:
        render_kpi("Simulated", "Yes" if auto.mode == "simulated" else "No", "acc")
    st.markdown("</div>", unsafe_allow_html=True)

    if remediation:
        st.markdown("### Approved Remediation Result")
        st.json(remediation.model_dump(mode="json"))
        if remediation.status == "failed":
            st.error(remediation.error or "Mock remediation failed.")
    elif res.approval_status == "awaiting_engineer_approval":
        st.warning("Awaiting engineer approval. No remediation has executed.")

    if auto.mode == "manual_commands":
        st.info("Automation is disabled - commands are provided for an engineer to run.")

    for step in auto.steps:
        cls = "completed" if step.result else "started"
        st.markdown(
            f'<div class="ev {cls}">'
            f'<span class="a">{step.name}</span> <span class="s">{step.status}</span><br/>'
            f'<span class="m">{step.detail}</span>'
            f'{f"<br/><span class=\"d\">$ {step.command}</span>" if step.command else ""}'
            f"</div>",
            unsafe_allow_html=True,
        )