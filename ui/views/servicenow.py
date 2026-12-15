"""Mock ServiceNow Incident Management console.

Standalone ITSM landing page that mimics a real ServiceNow instance: a console
header with connection status, six KPI cards, a searchable / filterable /
paginated incident queue, a right-hand preview panel, and an incident lifecycle
timeline. PLM Commander is intentionally NOT part of this console - it is only
invoked when the engineer explicitly clicks "Analyze with PLM Commander", which
plays the ServiceNow -> Commander handoff and only then navigates to the
Incident Details page.
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta

import pandas as pd
import streamlit as st

from plm_commander.models import Incident, IncidentState, Severity
from ui.common import get_incidents, get_run, set_page, start_analysis

_OPEN_STATES = {
    IncidentState.NEW,
    IncidentState.IN_PROGRESS,
    IncidentState.ASSESSED,
    IncidentState.PENDING_ESCALATION,
    IncidentState.ESCALATED,
}
_RESOLVED_STATES = {IncidentState.RESOLVED, IncidentState.CLOSED}
_AI_STATES = {IncidentState.IN_PROGRESS, IncidentState.ASSESSED}

_PAGE_SIZE = 6

_PRIO_COLOR = {"P1": "#f87171", "P2": "#fbbf24", "P3": "#60a5fa", "P4": "#34d399"}
_STATE_COLOR = {
    "New": "#60a5fa",
    "In Progress": "#fbbf24",
    "Assessed": "#a78bfa",
    "Pending Escalation": "#fb923c",
    "Escalated": "#f87171",
    "Resolved": "#34d399",
    "Closed": "#34d399",
}
_AI_STYLE = {"Ready": "#22d3ee", "Analyzed": "#a78bfa", "Resolved": "#34d399", "—": "#64748b"}

_CI_BY_SUBCAT = {
    "3DEXPERIENCE": "3DX Platform Server",
    "ENOVIA": "ENOVIA Application Server",
    "CATIA": "CATIA V5 / 3DEXPERIENCE Client",
}
_BS_BY_SUBCAT = {
    "3DEXPERIENCE": "3DEXPERIENCE Platform",
    "ENOVIA": "ENOVIA PLM",
    "CATIA": "CATIA Design Suite",
}

# Session-state keys
_SS_SELECTED = "sn_selected"
_SS_PAGE = "sn_page"
_SS_SEARCH = "sn_search"
_SS_PRIO = "sn_prio"
_SS_STATE = "sn_state"
_SS_GROUP = "sn_group"
_SS_SORT = "sn_sort"


def _user(name: str) -> str:
    if not name:
        return "—"
    return " ".join(p.capitalize() for p in name.replace(".", " ").split())


def _ai_status(inc: Incident) -> str:
    if inc.ai_analysis:
        return "Resolved" if inc.state in _RESOLVED_STATES else "Analyzed"
    return "Ready" if inc.state in _OPEN_STATES else "—"


def _config_item(inc: Incident) -> str:
    return _CI_BY_SUBCAT.get(inc.subcategory, f"{inc.subcategory} Service")


def _business_service(inc: Incident) -> str:
    return _BS_BY_SUBCAT.get(inc.subcategory, f"{inc.subcategory} Business Service")


def _attachments(inc: Incident) -> list[tuple[str, str, str, str]]:
    items = []
    if inc.log_file:
        items.append(("📄", inc.log_file, "application/log", "12.4 KB"))
    items.append(("🖼️", "screen_capture.png", "image/png", "486 KB"))
    items.append(("📎", f"{inc.number}_context.txt", "text/plain", "4.1 KB"))
    return items


def _related(inc: Incident, incidents: list[Incident]) -> list[Incident]:
    return [
        i for i in incidents
        if i.number != inc.number and i.subcategory == inc.subcategory
    ][:3]


def _activity(inc: Incident) -> list[dict]:
    rows: list[dict] = [{"who": _user(inc.caller), "what": "Incident created", "when": inc.created_at}]
    if inc.assigned_to and inc.assigned_to != "Unassigned":
        rows.append({"who": _user(inc.assigned_to), "what": f"Assigned to {inc.assignment_group}", "when": inc.updated_at})
    if inc.ai_analysis:
        rows.append({"who": "SupportPilot", "what": "AI analysis completed", "when": inc.updated_at})
    for note in inc.work_notes:
        rows.append({
            "who": note.get("source", "System"),
            "what": note.get("text", ""),
            "when": note.get("ts"),
        })
    rows.append({"who": "System", "what": f"State set to {inc.state.value}", "when": inc.updated_at})
    return rows


def _fmt_dt(value, fmt: str = "%H:%M · %d %b") -> str:
    try:
        if isinstance(value, str):
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return value.strftime(fmt)
    except Exception:
        return "—"


# ---------------------------------------------------------------------------
# Header + KPI cards
# ---------------------------------------------------------------------------
def _console_header() -> None:
    now = datetime.now()
    col = st.columns([2.2, 1, 1, 0.8], vertical_alignment="center")
    with col[0]:
        st.markdown(
            '<div class="sn-brand">'
            '<div class="sn-logo">SN</div>'
            '<div class="sn-title"><b>Mock ServiceNow</b>'
            '<div class="sn-sub">Incident Management</div></div>'
            '</div>',
            unsafe_allow_html=True,
        )
    with col[1]:
        st.markdown(
            '<div class="sn-conn"><span class="sn-dot"></span> Connected '
            '<div class="sn-conn-sub">to SupportPilot</div></div>',
            unsafe_allow_html=True,
        )
    with col[2]:
        st.markdown(
            f'<div class="sn-sync">Last Sync<br/><b>{now.strftime("%H:%M:%S")}</b></div>',
            unsafe_allow_html=True,
        )
    with col[3]:
        if st.button("⟳ Refresh Queue", key="sn_refresh", type="secondary", width="stretch"):
            st.rerun()


def _kpi_cards(incidents: list[Incident]) -> None:
    today = datetime.now().date()
    open_ = [i for i in incidents if i.state in _OPEN_STATES]
    resolved_today = [i for i in incidents if i.resolved_at and i.resolved_at.date() == today]
    critical = [i for i in incidents if i.priority == Severity.P1]
    awaiting = [i for i in incidents if i.state in _OPEN_STATES and not i.ai_analysis]
    escalated = [i for i in incidents if i.state in (IncidentState.ESCALATED, IncidentState.PENDING_ESCALATION)]
    recent = [i for i in incidents if i.updated_at and i.updated_at.date() == today]

    cards = [
        ("sn-open", "Open Incidents", str(len(open_)), "warn"),
        ("sn-resolved", "Resolved Today", str(len(resolved_today)), "ok"),
        ("sn-critical", "Critical (P1)", str(len(critical)), "err"),
        ("sn-awaiting", "Awaiting AI Analysis", str(len(awaiting)), "info"),
        ("sn-escalated", "Escalated", str(len(escalated)), "warn"),
        ("sn-recent", "Recently Updated", str(len(recent)), "info"),
    ]
    html = ['<div class="sn-kpi-row">']
    for icon, label, value, cls in cards:
        html.append(
            f'<div class="sn-kpi"><div class="sn-k-label">{label}</div>'
            f'<div class="sn-k-value {cls}">{value}</div></div>'
        )
    html.append("</div>")
    st.markdown("".join(html), unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Incident queue (main table)
# ---------------------------------------------------------------------------
def _queue_table(incidents: list[Incident]) -> None:
    ss = st.session_state

    # ---- filter toolbar ------------------------------------------------
    prios = [p.value for p in Severity]
    states = sorted({i.state.value for i in incidents})
    groups = sorted({i.assignment_group for i in incidents})

    def _flabel(label: str, pill: str = "", title: str = "") -> None:
        pill_html = f'<span class="sn-pill" title="{title}">{pill}</span>' if pill else ""
        st.markdown(f'<div class="sn-flabel">{label}{pill_html}</div>', unsafe_allow_html=True)

    def _ms_count(key: str, options: list[str]) -> tuple[list[str], str, str]:
        cur = ss.get(key, options)
        extra = max(0, len(cur) - 2)
        hidden = cur[2:]
        pill = f"+{extra} more" if extra else ""
        title = "Selected: " + ", ".join(cur) if cur else ""
        return cur, pill, title

    with st.container(key="sn_filter_row", horizontal=True, gap="large", vertical_alignment="bottom"):
        # ---- search ------------------------------------------------------
        with st.container(key="sn_c_search", width=300):
            _flabel("Search")
            ss[_SS_SEARCH] = st.text_input(
                "Search", placeholder="Number, description, caller…", key="sn_search_input",
                value=ss.get(_SS_SEARCH, ""), label_visibility="collapsed",
                icon=":material/search:", width="stretch",
            )
        # ---- priority ----------------------------------------------------
        with st.container(key="sn_c_prio", width=180):
            cur, pill, title = _ms_count(_SS_PRIO, prios)
            _flabel("Priority", pill, title)
            sel = st.multiselect("Priority", prios, default=cur, key="sn_f_prio",
                                 label_visibility="collapsed", width="stretch")
            ss[_SS_PRIO] = sel
        # ---- state -------------------------------------------------------
        with st.container(key="sn_c_state", width=220):
            cur, pill, title = _ms_count(_SS_STATE, states)
            _flabel("State", pill, title)
            sel = st.multiselect("State", states, default=cur, key="sn_f_state",
                                 label_visibility="collapsed", width="stretch")
            ss[_SS_STATE] = sel
        # ---- assignment group --------------------------------------------
        with st.container(key="sn_c_group", width=260):
            cur, pill, title = _ms_count(_SS_GROUP, groups)
            _flabel("Assignment Group", pill, title)
            sel = st.multiselect("Assignment Group", groups, default=cur, key="sn_f_group",
                                 label_visibility="collapsed", width="stretch")
            ss[_SS_GROUP] = sel
        # ---- sort ---------------------------------------------------------
        with st.container(key="sn_c_sort", width=170):
            _flabel("Sort by Created")
            ss[_SS_SORT] = st.selectbox(
                "Sort by Created", ["Newest first", "Oldest first", "Priority"], key="sn_f_sort",
                index=["Newest first", "Oldest first", "Priority"].index(ss.get(_SS_SORT, "Newest first")),
                label_visibility="collapsed", width="stretch",
            )
        # ---- clear (far right, same baseline) -----------------------------
        with st.container(key="sn_c_clear", width=96):
            _flabel("&nbsp;")
            if st.button("Clear", key="sn_clear", width="stretch", icon=":material/filter_alt_off:"):
                for k in (_SS_SEARCH, _SS_PRIO, _SS_STATE, _SS_GROUP, _SS_SORT, _SS_PAGE,
                          "sn_search_input", "sn_f_prio", "sn_f_state", "sn_f_group", "sn_f_sort"):
                    ss.pop(k, None)
                st.rerun()

    # ---- apply filters --------------------------------------------------
    q = (ss.get(_SS_SEARCH) or "").strip().lower()
    rows = []
    for inc in incidents:
        if inc.priority.value not in (ss.get(_SS_PRIO) or prios):
            continue
        if inc.state.value not in (ss.get(_SS_STATE) or states):
            continue
        if inc.assignment_group not in (ss.get(_SS_GROUP) or groups):
            continue
        if q and q not in f"{inc.number} {inc.title} {inc.short_description} {inc.caller}".lower():
            continue
        rows.append(inc)

    sort_mode = ss.get(_SS_SORT, "Newest first")
    if sort_mode == "Oldest first":
        rows.sort(key=lambda i: i.created_at)
    elif sort_mode == "Priority":
        rows.sort(key=lambda i: (i.priority.value, i.created_at), reverse=True)
    else:
        rows.sort(key=lambda i: i.created_at, reverse=True)

    total = len(rows)
    page = ss.get(_SS_PAGE, 0)
    pages = max(1, (total + _PAGE_SIZE - 1) // _PAGE_SIZE)
    if page >= pages:
        page = pages - 1
        ss[_SS_PAGE] = page
    start, end = page * _PAGE_SIZE, min((page + 1) * _PAGE_SIZE, total)
    page_rows = rows[start:end]

    st.caption(f"{total} incidents match the current filters • showing {start + 1}–{end} of {total}")
    if not page_rows:
        st.info("No incidents match the current filters.")
        return

    # ---- data table (clickable rows) ------------------------------------
    df = pd.DataFrame({
        "Incident": [i.number for i in page_rows],
        "Priority": [i.priority.value for i in page_rows],
        "Short Description": [i.short_description or i.title for i in page_rows],
        "Category": [i.subcategory for i in page_rows],
        "Assignment Group": [i.assignment_group for i in page_rows],
        "Assigned To": [_user(i.assigned_to) for i in page_rows],
        "State": [i.state.value for i in page_rows],
        "Created": [_fmt_dt(i.created_at, "%H:%M · %d %b") for i in page_rows],
        "AI Status": [_ai_status(i) for i in page_rows],
        "Action": ["Review →" if i.number == ss.get(_SS_SELECTED) else "Review" for i in page_rows],
    })

    styled = (
        df.style
        .map(lambda v: f"color:{_PRIO_COLOR.get(v, '#e6edf7')};font-weight:700" if v in _PRIO_COLOR else "")
        .map(lambda v: f"color:{_STATE_COLOR.get(v, '#e6edf7')};font-weight:600" if v in _STATE_COLOR else "")
        .map(lambda v: f"color:{_AI_STYLE.get(v, '#e6edf7')};font-weight:600" if v in _AI_STYLE else "")
        .map(lambda v: "color:#22d3ee;font-weight:700" if v == "Review →" else "")
    )
    ev = st.dataframe(
        styled,
        hide_index=True,
        width="stretch",
        height=370,
        on_select="rerun",
        selection_mode="single-row",
        key="sn_queue",
    )
    if ev and ev.selection.rows:
        idx = ev.selection.rows[0]
        if 0 <= idx < len(page_rows):
            ss[_SS_SELECTED] = page_rows[idx].number

    # ---- pagination ------------------------------------------------------
    p = st.columns([1, 2, 1])
    with p[0]:
        if st.button("← Previous", disabled=page == 0, width="stretch", key="sn_prev"):
            ss[_SS_PAGE] = max(0, page - 1)
            st.rerun()
    with p[1]:
        st.markdown(
            f'<div style="text-align:center;color:var(--text-dim);font-size:0.85rem">'
            f"Page {page + 1} of {pages}</div>",
            unsafe_allow_html=True,
        )
    with p[2]:
        if st.button("Next →", disabled=page >= pages - 1, width="stretch", key="sn_next"):
            ss[_SS_PAGE] = min(pages - 1, page + 1)
            st.rerun()


# ---------------------------------------------------------------------------
# Preview panel (right side)
# ---------------------------------------------------------------------------
def _preview(incidents: list[Incident]) -> None:
    ss = st.session_state
    number = ss.get(_SS_SELECTED)
    inc = next((i for i in incidents if i.number == number), None)

    if inc is None:
        st.markdown(
            '<div class="sn-preview empty">'
            '<div class="sn-pv-title">Incident Preview</div>'
            '<div class="sn-pv-empty">Select a row in the incident queue to preview it here.</div>'
            "</div>",
            unsafe_allow_html=True,
        )
        return

    st.markdown('<div class="sn-preview">', unsafe_allow_html=True)
    st.markdown(
        f'<div class="sn-pv-head">'
        f'<div class="sn-pv-number">{inc.number}</div>'
        f'<span class="badge p{inc.priority.value[1]}">{inc.priority.value}</span>'
        f'<span class="badge info" style="background:rgba(96,165,250,0.16);color:#60a5fa">{inc.state.value}</span>'
        f'</div>',
        unsafe_allow_html=True,
    )
    st.markdown(f'<div class="sn-pv-title">{inc.title}</div>', unsafe_allow_html=True)
    st.markdown(f'<div class="sn-pv-desc">{inc.description or inc.short_description}</div>', unsafe_allow_html=True)

    fields = [
        ("Priority", f'<span class="badge p{inc.priority.value[1]}">{inc.priority.value}</span>'),
        ("Affected User", _user(inc.caller)),
        ("Assignment Group", inc.assignment_group),
        ("Configuration Item", _config_item(inc)),
        ("Business Service", _business_service(inc)),
        ("Impact / Urgency", f"{inc.impact} / {inc.urgency}"),
        ("Category", f"{inc.category} · {inc.subcategory}"),
        ("Created", _fmt_dt(inc.created_at, "%d %b %Y · %H:%M")),
    ]
    html = ['<div class="sn-pv-grid">']
    for label, value in fields:
        html.append(f'<div class="sn-pv-item"><span class="sn-pv-k">{label}</span><span class="sn-pv-v">{value}</span></div>')
    html.append("</div>")
    st.markdown("".join(html), unsafe_allow_html=True)

    # Attachments
    st.markdown('<div class="sn-pv-head2">Attachments</div>', unsafe_allow_html=True)
    for icon, name, mime, size in _attachments(inc):
        st.markdown(
            f'<div class="sn-att"><span>{icon}</span><b>{name}</b>'
            f'<span class="sn-att-meta">{mime} · {size}</span></div>',
            unsafe_allow_html=True,
        )

    # Related incidents
    rel = _related(inc, incidents)
    st.markdown('<div class="sn-pv-head2">Related Incidents</div>', unsafe_allow_html=True)
    if rel:
        for r in rel:
            st.markdown(
                f'<div class="sn-rel"><span class="act-num">{r.number}</span> {r.title} '
                f'<span class="badge p{r.priority.value[1]}">{r.priority.value}</span></div>',
                unsafe_allow_html=True,
            )
    else:
        st.markdown('<div class="sn-pv-empty">No related incidents for this configuration item.</div>', unsafe_allow_html=True)

    # Activity
    st.markdown('<div class="sn-pv-head2">Activity</div>', unsafe_allow_html=True)
    for row in _activity(inc)[-4:]:
        st.markdown(
            f'<div class="sn-activity"><span class="sn-act-who">{row["who"]}</span> '
            f'<span class="sn-act-what">{row["what"]}</span>'
            f'<span class="sn-act-when">{_fmt_dt(row["when"], "%H:%M · %d %b")}</span></div>',
            unsafe_allow_html=True,
        )

    st.markdown("</div>", unsafe_allow_html=True)

    run = get_run(inc.number)
    if run and run.get("status") == "running":
        st.warning(f"Analysis for {inc.number} is already running.")
    if st.button(
        "Analyze Incident with SupportPilot",
        key=f"sn_analyze_preview_{inc.number}",
        type="primary",
        width="stretch",
    ):
        _analyze(inc)


# ---------------------------------------------------------------------------
# Action buttons + analyze handoff
# ---------------------------------------------------------------------------
def _analyze(inc: Incident) -> None:
    """Play the ServiceNow -> SupportPilot handoff, then launch the pipeline."""
    st.session_state["selected_incident"] = inc.number
    run = get_run(inc.number)
    if run and run.get("status") == "running":
        st.info(f"Analysis for {inc.number} is already running.")
        set_page("Live Execution Timeline")
        return
    st.session_state["_sn_analyzed"] = inc.number
    with st.status("Connecting to SupportPilot…", expanded=True) as status:
        status.update(label="Connecting to SupportPilot…", state="running")
        time.sleep(0.4)
        status.write(f"SupportPilot AI Copilot detected on {inc.assignment_group}.")
        status.update(label="Fetching Incident…", state="running")
        time.sleep(0.4)
        status.write(f"Fetching incident {inc.number} from ServiceNow (mock)…")
        status.update(label="Sending Incident Context…", state="running")
        time.sleep(0.4)
        status.write(f"Sending {inc.number} description, logs and knowledge pointers to Commander…")
        status.update(label="AI Pipeline Started", state="complete")
        status.write("Commander Agent is now running the analysis pipeline.")
        time.sleep(0.3)
    if start_analysis(inc.number):
        set_page("Live Execution Timeline")
    else:
        st.warning(f"Analysis for {inc.number} is already running.")
        set_page("Live Execution Timeline")


def _actions(incidents: list[Incident]) -> None:
    ss = st.session_state
    inc = next((i for i in incidents if i.number == ss.get(_SS_SELECTED)), None)

    if inc is None:
        st.markdown(
            '<div class="sn-actions empty">Select an incident to take action.</div>',
            unsafe_allow_html=True,
        )
        return

    st.markdown(
        f'<div class="sn-actions"><div class="sn-actions-title">Actions for '
        f'<span class="act-num">{inc.number}</span></div></div>',
        unsafe_allow_html=True,
    )
    a1, a2, a3, a4 = st.columns(4)
    with a1:
        if st.button("View Details", key="sn_view", width="stretch"):
            st.session_state["selected_incident"] = inc.number
            set_page("Incident Details")
    with a2:
        if st.button("Assign Engineer", key="sn_assign", width="stretch"):
            st.toast(f"Incident {inc.number} assigned to {inc.assignment_group} Engineer.")
    with a3:
        if st.button("Refresh", key="sn_actions_refresh", width="stretch"):
            st.rerun()
    with a4:
        if st.button("Close Preview", key="sn_close", width="stretch"):
            ss.pop(_SS_SELECTED, None)
            st.rerun()


# ---------------------------------------------------------------------------
# Bottom lifecycle timeline
# ---------------------------------------------------------------------------
def _timeline(incidents: list[Incident]) -> None:
    ss = st.session_state
    inc = next((i for i in incidents if i.number == ss.get(_SS_SELECTED)), None)
    if inc is None:
        return

    st.markdown(
        f'<div class="sn-tl-title">Incident Lifecycle · <span class="act-num">{inc.number}</span></div>',
        unsafe_allow_html=True,
    )
    if inc.ai_analysis:
        ai_dot, ai_label, ai_time = "ok", "AI Analysis Completed", inc.updated_at
    else:
        ai_dot, ai_label, ai_time = "info", "AI Analysis Pending", None
    if inc.assigned_to and inc.assigned_to != "Unassigned":
        asg_dot, asg_label, asg_time = "ok", "Assigned", inc.updated_at
    else:
        asg_dot, asg_label, asg_time = "info", "Unassigned", None

    steps = [
        ("ok", "Created", inc.created_at),
        (asg_dot, asg_label, asg_time),
        (ai_dot, ai_label, ai_time),
        ("warn", "Awaiting Engineer", inc.updated_at),
    ]
    if inc.state in _RESOLVED_STATES:
        steps[-1] = ("ok", f"{inc.state.value} by SupportPilot", inc.resolved_at or inc.updated_at)
    elif inc.state in (IncidentState.ESCALATED, IncidentState.PENDING_ESCALATION):
        steps[-1] = ("err", f"{inc.state.value} · {inc.escalation_team or 'Escalation'}", inc.updated_at)

    html = ['<div class="sn-timeline">']
    for i, (dot, label, when) in enumerate(steps):
        connector = '<span class="sn-tl-arrow">↓</span>' if i < len(steps) - 1 else ""
        html.append(
            f'<div class="sn-tl-step"><span class="vt-dot {dot}"></span>'
            f'<div class="sn-tl-label">{label}</div>'
            f'<div class="sn-tl-time">{_fmt_dt(when) if when else "—"}</div></div>{connector}'
        )
    html.append("</div>")
    st.markdown("".join(html), unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Main render
# ---------------------------------------------------------------------------
def render() -> None:
    incidents = get_incidents()

    _console_header()

    st.markdown(
        '<div class="sn-banner-strip">'
        "SupportPilot monitors this queue as an external AI Copilot. Handing an "
        'incident to it never starts automatically - click '
        "<b>Analyze Incident with SupportPilot</b>.</div>",
        unsafe_allow_html=True,
    )

    _kpi_cards(incidents)

    st.markdown("### Incident Queue", )
    st.caption("Open incidents awaiting triage — click a row to preview, or review below")
    main, side = st.columns([2.7, 1.0], gap="large")
    with main:
        _queue_table(incidents)
        _actions(incidents)
    with side:
        _preview(incidents)

    _timeline(incidents)

    st.markdown(
        "<hr/><div style='color:#8fa3c0;font-size:0.8rem'>Engineer raises incident "
        "in ServiceNow (Mock) → SupportPilot fetches the incident on demand → "
        "Commander Agent runs the analysis pipeline → findings written back to ServiceNow.</div>",
        unsafe_allow_html=True,
    )
