"""Incident Details view.

Shows the ServiceNow incident record without running any AI. The Commander
Agent is only launched when the user explicitly clicks "Start AI Analysis".
"""

from __future__ import annotations

import streamlit as st

from ui.common import get_incidents, render_header, set_page, start_analysis
from plm_commander.models import Incident


def _selected() -> Incident | None:
    number = st.session_state.get("selected_incident")
    if not number:
        return None
    return next((i for i in get_incidents() if i.number == number), None)


def render() -> None:
    render_header()
    inc = _selected()
    if inc is None:
        st.info("No incident selected. Pick one from the **Mock ServiceNow** queue first.")
        if st.button("Open Mock ServiceNow", type="primary"):
            set_page("ServiceNow (Mock)")
        return

    cols = st.columns([1, 1, 4, 2])
    cols[0].markdown(
        f"<span class='badge p{inc.priority.value[1]}'>{inc.priority.value}</span>",
        unsafe_allow_html=True,
    )
    cols[1].markdown(f"<b>{inc.number}</b>", unsafe_allow_html=True)
    cols[2].markdown(f"<b>{inc.title}</b>", unsafe_allow_html=True)
    cols[3].markdown(
        f"<span class='tag'>State: {inc.state.value}</span>", unsafe_allow_html=True
    )

    st.markdown("### Incident Details")
    st.markdown(
        f'<div class="panel"><table class="kv">'
        f"<tr><td>Short Description</td><td>{inc.short_description}</td></tr>"
        f"<tr><td>Priority</td><td>{inc.priority.value}</td></tr>"
        f"<tr><td>Impact / Urgency</td><td>{inc.impact} / {inc.urgency}</td></tr>"
        f"<tr><td>Status</td><td>{inc.state.value}</td></tr>"
        f"<tr><td>Assignment Group</td><td>{inc.assignment_group}</td></tr>"
        f"<tr><td>Reported By (Caller)</td><td>{inc.caller}</td></tr>"
        f"<tr><td>Category / Subcategory</td><td>{inc.category} / {inc.subcategory}</td></tr>"
        f"<tr><td>Created</td><td>{inc.created_at.isoformat()}</td></tr>"
        f"<tr><td>Age</td><td>{inc.age_minutes:.0f} minutes</td></tr>"
        f"<tr><td>Description</td><td>{inc.description}</td></tr>"
        f"</table></div>",
        unsafe_allow_html=True,
    )

    st.markdown("### AI Analysis")
    st.caption(
        "AI is **not** run automatically. Click below to hand this incident to the "
        "SupportPilot Commander Agent and watch the pipeline execute step by step."
    )
    c1, c2 = st.columns([1, 3])
    if c1.button("Start AI Analysis", type="primary"):
        start_analysis(inc.number)
        set_page("Live Execution Timeline")
    if c2.button("Back to ServiceNow"):
        set_page("ServiceNow (Mock)")
