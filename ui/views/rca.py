"""RCA Report Viewer (downloadable) view."""

from __future__ import annotations

import streamlit as st

from ui.common import active_result, render_header


def render() -> None:
    render_header()
    res = active_result()
    if not res or not res.report:
        st.info("Run an analysis first.")
        return

    md = res.report.to_markdown()

    st.markdown("### RCA Report")
    st.markdown(
        f'<div class="blockquote"><b>Summary:</b> {res.report.summary}</div>',
        unsafe_allow_html=True,
    )

    st.download_button(
        "Download RCA (Markdown)",
        data=md,
        file_name=f"{res.report.incident_number}_rca.md",
        mime="text/markdown",
        type="primary",
    )

    import base64

    b64 = base64.b64encode(md.encode("utf-8")).decode()
    st.components.v1.html(
        f"""
        <style>
          body {{ background:#0b0f19; color:#e6edf7; font-family:Segoe UI, sans-serif; padding:2rem; }}
          pre {{ background:#121a2b; border:1px solid #22304d; border-radius:10px; padding:1.5rem; white-space:pre-wrap; }}
        </style>
        <h2 style="color:#22d3ee">Preview</h2>
        <pre>{md}</pre>
        """,
        height=640,
        scrolling=True,
    )