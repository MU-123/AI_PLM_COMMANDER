"""SupportPilot Streamlit dashboard entry point.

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
from ui.views import SECTION_SUBVIEWS, VIEWS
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
    settings,
    servicenow,
    servicenow_update,
    timeline,
    verification,
)

st.set_page_config(
    page_title="SupportPilot",
    page_icon="🛰️",
    layout="wide",
    initial_sidebar_state="expanded",
)

common.load_css()

# ensure seed data (shared singleton ServiceNow store, seeded once if empty)
common.get_orchestrator()

# Sidebar navigation
with st.sidebar:
    st.markdown("### SupportPilot")
    st.caption("Agentic AI • Incident Resolution")
    labels = list(VIEWS.keys())
    default_idx = 0  # land on the Home dashboard
    if st.session_state.get("page") in labels:
        default_idx = labels.index(st.session_state["page"])
    choice = st.radio("Navigate", labels, index=default_idx, label_visibility="collapsed")
    st.session_state["page"] = choice

    # Live workflow stepper: updates dynamically as stages finish.
    st.markdown("<hr/><div class='stepper'>", unsafe_allow_html=True)
    st.markdown("#### Workflow Progress")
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
        "<hr/><div style='color:#8fa3c0;font-size:0.75rem'>Mock integrations • "
        "ChromaDB RAG • MCP</div>",
        unsafe_allow_html=True,
    )

options = SECTION_SUBVIEWS[choice]
subview_key = f"subview_{choice}"
current_subview = st.session_state.get(subview_key, options[0])
if current_subview not in options:
    current_subview = options[0]
    st.session_state[subview_key] = current_subview

st.markdown(
    f'<div class="workspace-label"><span>Workspace</span><b>{choice}</b></div>',
    unsafe_allow_html=True,
)
subview = st.radio(
    "Workspace view",
    options,
    index=options.index(current_subview),
    key=subview_key,
    horizontal=True,
    label_visibility="collapsed",
)

if choice == "Overview":
    home.render()
elif choice == "Incident Management":
    if subview == "Incident Preview":
        incident.render()
    else:
        servicenow.render()
elif choice == "AI Investigation":
    if subview == "Log Analysis":
        log_viewer.render()
    elif subview == "Knowledge RAG":
        knowledge.render()
    elif subview == "Root Cause":
        root_cause.render()
    elif subview == "Recommendations":
        recommendations.render()
    elif subview == "RCA Report":
        rca.render()
    else:
        timeline.render()
elif choice == "Resolution Center":
    if subview == "Automation":
        automation.render()
    elif subview == "Verification":
        verification.render()
    elif subview == "ServiceNow Update":
        servicenow_update.render()
    elif subview == "RCA Report":
        rca.render()
    else:
        approval.render()
elif choice == "Integrations & MCP":
    mcp.render()
elif choice == "Analytics":
    analytics.render()
elif choice == "Settings":
    settings.render()
