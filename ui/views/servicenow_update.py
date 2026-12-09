"""ServiceNow Update view.

Renders the incident record the way it now looks in Mock ServiceNow after the
Commander Agent wrote its findings back: an update banner, an incident info
card grid, the timestamped work notes Commander added, and a vertical update
timeline with the final outcome (Resolved or Escalated).
"""

from __future__ import annotations

from datetime import datetime

import streamlit as st

from plm_commander.models import AnalysisResult, Incident, IncidentState
from ui.common import active_result, get_incidents, get_run, render_header, set_page


def _fmt_ts(value) -> str:
    if isinstance(value, datetime):
        return value.strftime("%H:%M · %d %b %Y")
    try:
        return datetime.fromisoformat(str(value)).strftime("%H:%M · %d %b %Y")
    except Exception:
        return "—"


def _section(icon: str, title: str, subtitle: str = "") -> None:
    sub = f'<span class="sec-sub">{subtitle}</span>' if subtitle else ""
    st.markdown(
        f'<div class="sn-section"><span class="sn-section-icon">{icon}</span>'
        f"<h2>{title}</h2></div>{sub}",
        unsafe_allow_html=True,
    )


def _category(text: str) -> str:
    low = text.lower()
    if "copilot completed analysis" in low or "suggested first action" in low:
        return "AI Analysis"
    if "health check" in low or "verified" in low:
        return "Verification"
    if "escalat" in low:
        return "Escalation"
    return "Update"


def _resolve_notes(res: AnalysisResult, inc: Incident) -> list[dict]:
    notes = list(inc.work_notes or [])
    if notes:
        return [
            {
                "time": note.get("ts"),
                "author": note.get("source", "PLM Commander"),
                "category": _category(note.get("text", "")),
                "text": note.get("text", ""),
            }
            for note in notes
        ]

    # Reconstruct the notes Commander writes from the recorded analysis so the
    # page is still populated after a restart (never hardcoded text).
    ver_ts = _event_ts(res, "Incident Verification", "completed") or inc.updated_at
    patch_ts = next(
        (
            ev.get("ts", "")
            for ev in res.timeline
            if ev.get("agent") == "Commander" and "ServiceNow updated" in ev.get("message", "")
        ),
        ver_ts,
    )
    top = res.resolution.recommendations[0] if res.resolution.recommendations else None
    ver = res.verification
    if ver and ver.is_resolved:
        first = "Incident verified: health check PASS, service Running. Resolved by automation."
        second = (
            "PLM Commander AI copilot completed analysis."
            f" Suggested first action: {top.action if top else 'n/a'}. Verified: health check PASS."
        )
    else:
        esc = res.escalation
        team = esc.recommended_team if esc else res.report.escalation_team if res.report else "Support"
        reason = esc.reason if esc else res.report.escalation_reason if res.report else ""
        first = f"Verification FAILED; escalated to {team}. {reason}"
        second = (
            "PLM Commander AI copilot completed analysis."
            f" Suggested first action: {top.action if top else 'n/a'}. Escalated to {team}."
        )
    return [
        {"time": ver_ts, "author": "PLM Commander", "category": "Verification", "text": first},
        {"time": patch_ts, "author": "PLM Commander", "category": "AI Analysis", "text": second},
    ]


def _event_ts(res: AnalysisResult, agent: str, status: str = "completed") -> str:
    for ev in res.timeline:
        if ev.get("agent") == agent and ev.get("status") == status:
            return ev.get("ts", "")
    return ""


def _build_timeline(res: AnalysisResult, notes: list[dict], escalated: bool) -> list[dict]:
    team = ""
    if escalated:
        esc = res.escalation
        team = esc.recommended_team if esc else (res.report.escalation_team if res.report else "Support")

    steps: list[dict] = [
        {
            "dot": "ok",
            "title": "AI Analysis Completed",
            "time": _event_ts(res, "Automation") or _event_ts(res, "Resolution Recommendation"),
        },
        {
            "dot": "ok",
            "title": "Work Notes Added",
            "time": notes[0]["time"] if notes else "",
        },
        {
            "dot": "ok",
            "title": "Recommendation Added",
            "time": notes[1]["time"] if len(notes) > 1 else "",
        },
        {
            "dot": "ok",
            "title": "Verification Completed",
            "time": _event_ts(res, "Incident Verification"),
        },
        {
            "dot": "warn" if escalated else "ok",
            "title": f"Escalated to {team}" if escalated else "Incident Successfully Resolved",
            "time": _event_ts(res, "Commander", "completed")
            or (notes[-1]["time"] if notes else ""),
        },
        {
            "dot": "ok",
            "title": "Incident Updated",
            "time": _event_ts(res, "Commander", "completed"),
        },
    ]
    fallback = notes[-1]["time"] if notes else res.incident.updated_at
    for step in steps:
        if not step["time"]:
            step["time"] = fallback
    return steps


def render() -> None:
    render_header()
    run = get_run()
    res = active_result()
    if run is None or run.get("status") != "done" or res is None:
        st.info("Let the Live Execution finish first; the ServiceNow update happens after verification.")
        return

    inc = next((i for i in get_incidents() if i.number == res.incident.number), res.incident)
    escalated = bool(res.verification and not res.verification.is_resolved)
    notes = _resolve_notes(res, inc)
    timeline = _build_timeline(res, notes, escalated)

    sync_payload = inc.ai_analysis or {}
    sync_ok = (
        sync_payload.get("verification", {}).get("is_resolved")
        == (res.verification.is_resolved if res.verification else None)
    )
    st.markdown("### Synchronization Status")
    st.caption(
        "AI analysis and incident state match the shared Mock ServiceNow backend."
        if sync_ok
        else "The shared Mock ServiceNow backend is authoritative; synchronization is pending."
    )
    st.json(
        {
            "incident_state": inc.state.value,
            "lifecycle_status": inc.lifecycle_status,
            "approval_status": inc.approval.status.value if inc.approval else "none",
            "remediation_status": inc.remediation.status if inc.remediation else "none",
            "ai_analysis_present": bool(inc.ai_analysis),
        }
    )

    # ------------------------------------------------------ 1. Update summary
    if escalated:
        st.markdown(
            '<div class="sn-banner err">'
            '<div class="sn-b-icon">⚠️</div>'
            "<div>"
            f'<div class="sn-b-title">Incident {inc.number} requires escalation.</div>'
            '<div class="sn-b-sub">Work Notes and Escalation Recommendation have been '
            "added to ServiceNow.</div>"
            "</div></div>",
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            '<div class="sn-banner ok">'
            '<div class="sn-b-icon">✅</div>'
            "<div>"
            f'<div class="sn-b-title">Incident {inc.number} successfully updated in Mock ServiceNow</div>'
            '<div class="sn-b-sub">AI analysis, work notes, RCA report and recommendations '
            "have been synchronized with the incident.</div>"
            "</div></div>",
            unsafe_allow_html=True,
        )

    # -------------------------------------------------- 2. Incident information
    _section("📋", "Incident Information")
    state_cls = "ok" if inc.state in (IncidentState.RESOLVED, IncidentState.CLOSED) else ("warn" if inc.state in (IncidentState.PENDING_ESCALATION, IncidentState.ESCALATED) else "info")
    status_cls = "ok" if not escalated else "err"
    assigned_to = inc.assigned_to
    if not assigned_to or assigned_to == "Unassigned":
        base = inc.assignment_group.replace(" Team", "").replace(" Support", "").replace(" L1", "")
        assigned_to = f"{base} Engineer"
    esc = res.escalation if escalated else None
    if escalated and esc and esc.recommended_team:
        assigned_to = f"{esc.recommended_team} Engineer"

    cards = [
        ("Incident", inc.number),
        ("State", f'<span class="badge {state_cls}">{inc.state.value}</span>'),
        ("Priority", f'<span class="badge p{inc.priority.value[1]}">{inc.priority.value}</span>'),
        ("Assignment Group", inc.assignment_group),
        ("Assigned To", assigned_to),
        ("Reported By", inc.caller or "—"),
        ("Updated By", "PLM Commander AI"),
        ("Updated Time", _fmt_ts(inc.updated_at)),
        ("Created", _fmt_ts(inc.created_at)),
        ("Resolution Status", f'<span class="badge {status_cls}">{"Resolved" if not escalated else "Escalated"}</span>'),
        ("Impact / Urgency", f"{inc.impact} / {inc.urgency}"),
        ("Category", f"{inc.category} · {inc.subcategory}"),
    ]
    html = ['<div class="info-grid">']
    for label, value in cards:
        html.append(
            f'<div class="info-card"><div class="k">{label}</div>'
            f'<div class="v">{value}</div></div>'
        )
    html.append("</div>")
    st.markdown("".join(html), unsafe_allow_html=True)

    # -------------------------------------------------------- 3. Work notes
    _section("💬", "ServiceNow Work Notes", "Notes appended to the incident by PLM Commander")
    note_html = ['<div class="note-list">']
    for note in notes:
        cat_cls = {"Verification": "ok", "Escalation": "err", "AI Analysis": "info"}.get(note["category"], "info")
        note_html.append(
            '<div class="note-card">'
            '<div class="note-head">'
            f'<span class="note-time">{_fmt_ts(note["time"])}</span>'
            f'<span class="note-author">{note["author"]}</span>'
            f'<span class="badge {cat_cls}">{note["category"]}</span>'
            "</div>"
            f'<div class="note-msg">{note["text"]}</div>'
            "</div>"
        )
    note_html.append("</div>")
    st.markdown("".join(note_html), unsafe_allow_html=True)

    # -------------------------------------------------------- 4. Update timeline
    _section("🕘", "Update Timeline", "Step-by-step of what changed on the ServiceNow record")
    tl_html = ['<div class="vtimeline">']
    for step in timeline:
        tl_html.append(
            '<div class="vt-item">'
            f'<span class="vt-dot {step["dot"]}"></span>'
            f'<div class="vt-title">{step["title"]}</div>'
            f'<div class="vt-time">{_fmt_ts(step["time"])}</div>'
            "</div>"
        )
    tl_html.append("</div>")
    st.markdown("".join(tl_html), unsafe_allow_html=True)

    # -------------------------------------------------------- action buttons
    st.markdown("<div style='height:0.8rem'></div>", unsafe_allow_html=True)
    b1, b2, b3, b4 = st.columns(4)
    with b1:
        if st.button("← Back to Verification", use_container_width=True):
            set_page("Incident Verification")
    with b2:
        if res.report:
            st.download_button(
                "Download RCA Report",
                data=res.report.to_markdown(),
                file_name=f"{res.report.incident_number}_rca.md",
                mime="text/markdown",
                type="primary",
                use_container_width=True,
            )
    with b3:
        if st.button("View Incident", use_container_width=True):
            st.session_state["selected_incident"] = inc.number
            set_page("Incident Details")
    with b4:
        if st.button("Return to Dashboard", use_container_width=True):
            set_page("Dashboards / Home")
