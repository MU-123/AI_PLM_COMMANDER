"""Root Cause Analysis view."""

from __future__ import annotations

import streamlit as st

from ui.common import active_result, render_header


def render() -> None:
    render_header()
    res = active_result()
    if not res or not res.root_cause:
        st.info("Run an analysis first.")
        return
    rc = res.root_cause

    st.markdown("### Root Cause Assessment")
    st.markdown(
        f'<div class="panel">'
        f'<div class="kpi"><div class="label">Confidence</div>'
        f'<div class="value acc">{rc.confidence:.0%}</div></div>'
        f'<h3>Probable cause</h3><p><b>{rc.cause}</b></p>'
        f'<p style="color:var(--text-dim)">{rc.explanation}</p>'
        f"</div>",
        unsafe_allow_html=True,
    )

    st.markdown("### Supporting Evidence")
    for e in rc.supporting_evidence:
        st.markdown(
            f'<div class="ev completed"><span class="a">evidence</span> <span class="m">{e}</span></div>',
            unsafe_allow_html=True,
        )