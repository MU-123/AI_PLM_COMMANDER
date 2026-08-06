"""Resolution Recommendations view."""

from __future__ import annotations

import streamlit as st

from ui.common import active_result, render_header
from plm_commander.models import Recommendation


def render() -> None:
    render_header()
    res = active_result()
    if not res:
        st.info("Run an analysis first.")
        return

    st.markdown("### Ranked Recommendations")
    recs = res.resolution.recommendations
    width = 100 / max((recs[0].confidence if recs else 1), 0.01)
    for i, r in enumerate(recs, 1):
        pct = f"{r.confidence:.0%}"
        st.markdown(
            f'<div class="panel"><div class="rec">'
            f'<span class="tag">#{i}</span>'
            f'<div style="flex:1"><div class="name">{r.action}</div>'
            f'<div style="color:var(--text-dim);font-size:0.82rem;">{r.detail}</div>'
            f'{"<span class=\"tag\" style=\"background:var(--accent-2)\">automatable</span>" if r.automated else ""}</div>'
            f'<span class="conf">{pct}</span></div>'
            f'<div style="height:6px;background:#0b0f19;border-radius:4px;">'
            f'<div style="height:6px;width:{int(r.confidence / width * 100)}%;'
            f'background:var(--accent);border-radius:4px;"></div></div></div>',
            unsafe_allow_html=True,
        )

    st.markdown("## Recommended Action")
    if recs:
        st.markdown(
            f'<div class="blockquote"><b>Do this first:</b> {recs[0].action} '
            f"({recs[0].confidence:.0%})</div>",
            unsafe_allow_html=True,
        )