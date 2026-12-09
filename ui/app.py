"""PLM Commander Streamlit dashboard entry point.

Run with:  streamlit run ui/app.py
"""

from __future__ import annotations

import os
import sys

# Streamlit only prepends the script's own folder to sys.path, so the repo
# root (which holds the `ui` and `plm_commander` packages) would not be
# importable when launched as `streamlit run ui/app.py`. Add it explicitly.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import streamlit as st

from ui import common
from ui.views import VIEWS
from ui.views import (
    analytics,
    approval,
    automation,
    home,
    incident,
    knowledge,
    log_viewer,
    mcp,
    rca,
    recommendations,
    root_cause,
    servicenow,
    servicenow_update,
    timeline,
    verification,
)

st.set_page_config(
    page_title="PLM Commander",
    page_icon="🛰️",
    layout="wide",
    initial_sidebar_state="expanded",
)

common.load_css()

# ensure seed data (shared singleton ServiceNow store, seeded once if empty)
common.get_orchestrator()

# Sidebar navigation
with st.sidebar:
    st.markdown("### PLM Commander")
    st.caption("AI Copilot • PLM Support")
    labels = list(VIEWS.keys())
    default_idx = 0  # land on the Home dashboard
    if st.session_state.get("page") in labels:
        default_idx = labels.index(st.session_state["page"])
    choice = st.radio("Navigate", labels, index=default_idx, label_visibility="collapsed")
    st.session_state["page"] = choice

    # Live workflow stepper: updates dynamically as stages finish.
    st.markdown("<hr/><div class='stepper'>", unsafe_allow_html=True)
    st.markdown("#### Agent Pipeline")
    run = common.get_run()
    done = run is not None and run.get("status") == "done"
    playback = st.session_state.get("playback_index", 0)
    for i, label in enumerate(common.STAGE_LABELS):
        if done or i < playback:
            mark = "✅"
        elif run is not None and run.get("status") == "running" and i == playback:
            mark = "⏳"
        else:
            mark = "○"
        st.caption(f"{mark} {label}")
    st.markdown("</div>", unsafe_allow_html=True)

    st.markdown(
        "<hr/><div style='color:#8fa3c0;font-size:0.75rem'>Mock ServiceNow • "
        "Mock Jira/Teams/Email • ChromaDB RAG</div>",
        unsafe_allow_html=True,
    )

module = VIEWS[choice]
if module == "servicenow":
    servicenow.render()
elif module == "home":
    home.render()
elif module == "incident":
    incident.render()
elif module == "timeline":
    timeline.render()
elif module == "log_viewer":
    log_viewer.render()
elif module == "knowledge":
    knowledge.render()
elif module == "root_cause":
    root_cause.render()
elif module == "recommendations":
    recommendations.render()
elif module == "automation":
    automation.render()
elif module == "approval":
    approval.render()
elif module == "mcp":
    mcp.render()
elif module == "verification":
    verification.render()
elif module == "servicenow_update":
    servicenow_update.render()
elif module == "rca":
    rca.render()
elif module == "analytics":
    analytics.render()
