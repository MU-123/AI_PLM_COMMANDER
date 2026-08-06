"""Log Viewer view - rendered from analysis and raw source file."""

from __future__ import annotations

import streamlit as st

from plm_commander.config import settings
from plm_commander.models import LogEvidence
from ui.common import active_result, incident_log_path, render_header


def _ev_color(level: str) -> str:
    lvl = level.upper()
    if lvl in ("ERROR", "FATAL"):
        return "err"
    if lvl == "WARN":
        return "warn"
    if lvl == "DEBUG":
        return "debug"
    return "info"


def render_analysis_evidence(evidence: list[LogEvidence]) -> None:
    for ev in evidence:
        st.markdown(
            f'<div class="panel"><span class="tag">{ev.error_type}</span> '
            f"<b>x{ev.count}</b> &nbsp; {ev.service} &nbsp; <i>{ev.timestamp}</i><br/>"
            f'<span class="log-line {_ev_color(ev.level)}">{ev.message}</span></div>',
            unsafe_allow_html=True,
        )


def render_log_text(limit: int = 60, incident=None) -> None:
    path = incident_log_path(incident)
    if not path.exists():
        st.markdown("_No log file._")
        return
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    shown = lines[:limit]
    html = "".join(
        f'<div class="log-line {_ev_color(l.split(" ", 2)[1] if len(l.split(" ", 2)) > 1 else "info")}">{l}</div>'
        for l in shown
    )
    st.markdown(html, unsafe_allow_html=True)


def render() -> None:
    render_header()
    res = active_result()
    if not res:
        st.info("Run an analysis first.")
        return
    st.markdown("### Log Analysis")
    st.markdown(
        f'<div class="blockquote">{res.log_analysis.summary}</div>', unsafe_allow_html=True
    )
    cols = st.columns(3)
    cols[0].metric("Total lines", res.log_analysis.total_lines)
    cols[1].metric("Errors found", res.log_analysis.errors_found)
    cols[2].metric("Dominant error", res.log_analysis.primary_error.error_type if res.log_analysis.primary_error else "-")

    st.markdown("### Detected Error Signatures")
    render_analysis_evidence(res.log_analysis.evidence)

    st.markdown("### Application Log (raw)")
    show_raw = st.toggle("Show raw log lines", value=True)
    if show_raw:
        st.caption(f"Source: {incident_log_path(res.incident)}")
        render_log_text(incident=res.incident)