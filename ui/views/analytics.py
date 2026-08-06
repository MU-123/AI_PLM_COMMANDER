"""Executive Analytics Center.

A fully data-driven enterprise operations dashboard (ServiceNow Performance
Analytics / Grafana feel). Every KPI, chart, table and insight is derived live
from the Mock ServiceNow repository and the recorded AI run history - nothing
is hardcoded, and every completed incident updates the whole page.
"""

from __future__ import annotations

import io
import time
from datetime import date, datetime, timedelta

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from plm_commander.services.analytics import build_dashboard, export_rows
from ui.common import completed_runs, get_incidents, get_run, render_header, set_page

_ICONS = {
    "total": "🗂️", "open": "⏳", "in_progress": "🔄", "resolved": "✅",
    "escalated": "🚨", "mttr": "⏱️", "accuracy": "🎯", "automation": "🤖",
    "confidence": "🧠",
}
_PRIORITY_COLORS = {"P1": "#f87171", "P2": "#fbbf24", "P3": "#60a5fa", "P4": "#34d399"}
_STACK_COLORS = {"open": "#64748b", "in_progress": "#fbbf24", "resolved": "#34d399", "escalated": "#f87171"}


def _section(title: str, subtitle: str = "") -> None:
    sub = f'<div class="sec-sub">{subtitle}</div>' if subtitle else ""
    st.markdown(f'<div class="sec"><h2>{title}</h2>{sub}</div>', unsafe_allow_html=True)


_CHART_HEIGHT = 400          # fixed minimum chart height (px)
_FULL_CHART_HEIGHT = 430     # tall height for full-width charts
_CHART_MARGIN = dict(t=90, b=75, l=50, r=30)  # top margin leaves room for title/legend


def _style(fig: go.Figure, height: int = _CHART_HEIGHT, legend: bool = True) -> go.Figure:
    fig.update_layout(
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#e6edf7", size=12),
        height=height,
        margin=_CHART_MARGIN,
        transition=dict(duration=350, easing="cubic-in-out"),
        hoverlabel=dict(bgcolor="#0f172a", bordercolor="#22304d", font_color="#e6edf7"),
    )
    if legend:
        # Horizontal legend placed BELOW the plot area so it never overlaps
        # the title or the graph; wraps automatically when space is tight.
        fig.update_layout(
            legend=dict(
                orientation="h",
                yanchor="top",
                y=-0.24,
                xanchor="center",
                x=0.5,
                font=dict(size=11, color="#cbd5e1"),
            ),
        )
    return fig


def _chart_card(title: str, subtitle: str, fig: go.Figure, footer: str = "",
                height: int = _CHART_HEIGHT) -> None:
    """Render a chart inside a bordered card: title, subtitle, chart, footer."""
    with st.container(border=True):
        st.markdown(f'<div class="cc-title">{title}</div>', unsafe_allow_html=True)
        if subtitle:
            st.markdown(f'<div class="cc-sub">{subtitle}</div>', unsafe_allow_html=True)
        st.plotly_chart(
            fig,
            width="stretch",
            height=height,
            config={"responsive": True, "displayModeBar": False},
        )
        if footer:
            st.markdown(f'<div class="cc-foot">{footer}</div>', unsafe_allow_html=True)


def _sparkline(values: list[float], color: str, w: int = 110, h: int = 34) -> str:
    if len(values) < 2:
        values = [0.0, 0.0]
    mn, mx = min(values), max(values)
    rng = (mx - mn) or 1.0
    n = len(values)
    pts = []
    for i, v in enumerate(values):
        x = (i / (n - 1)) * w
        y = h - 2 - ((v - mn) / rng) * (h - 6)
        pts.append(f"{x:.1f},{y:.1f}")
    area = f"{pts[0]} {w},{h-2} 0,{h-2} " + " ".join(pts[1:]) + ""
    return (
        f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
        f'<polygon points="{area}" fill="{color}" opacity="0.12"/>'
        f'<polyline points="{" ".join(pts)}" fill="none" stroke="{color}" '
        f'stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>'
    )


def _kpi_cards(cards: list[dict]) -> None:
    html = ['<div class="ekpi-row">']
    for card in cards:
        value = card["fmt"].format(card["value"])
        prev = card["fmt"].format(card["previous"])
        arrow = "▲" if card["up"] else "▼"
        trend_cls = "good" if card["good"] else "bad"
        spark_color = "#34d399" if card["good"] else "#f87171"
        html.append(
            f'<div class="ekpi">'
            f'<div class="ekpi-top"><span class="ekpi-icon">{_ICONS.get(card["key"], "📊")}</span>'
            f'<span class="ekpi-label">{card["label"]}</span></div>'
            f'<div class="ekpi-value">{value}</div>'
            f'<div class="ekpi-spark">{_sparkline(card.get("spark", []), spark_color)}</div>'
            f'<div class="ekpi-trend {trend_cls}">{arrow} {card["pct"]:+.1f}% '
            f'<span class="prev">vs {prev}</span></div>'
            f"</div>"
        )
    html.append("</div>")
    st.markdown("".join(html), unsafe_allow_html=True)


def _metric_cards(items: list[tuple[str, str, str]]) -> None:
    html = ['<div class="ekpi-row">']
    for icon, label, value in items:
        html.append(
            f'<div class="ekpi"><div class="ekpi-icon">{icon}</div>'
            f'<div class="ekpi-label">{label}</div>'
            f'<div class="ekpi-value" style="font-size:1.15rem">{value}</div></div>'
        )
    html.append("</div>")
    st.markdown("".join(html), unsafe_allow_html=True)


def _trend_chart(data: dict) -> go.Figure:
    days = [d["day"] for d in data["trend"]]
    counts = [d["count"] for d in data["trend"]]
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=days, y=counts, mode="lines+markers", name="Incidents",
            line=dict(color="#22d3ee", width=3, shape="spline"),
            marker=dict(size=6, color="#22d3ee"),
            fill="tozeroy", fillcolor="rgba(34,211,238,0.08)",
            hovertemplate="%{x}<br>Incidents: %{y}<extra></extra>",
        )
    )
    fig.update_layout(yaxis_title="Incidents")
    return _style(fig, height=_FULL_CHART_HEIGHT, legend=False)


def _status_area(data: dict) -> go.Figure:
    fig = go.Figure()
    days = [d["day"] for d in data["status_series"]]
    for key, label in (("open", "Open"), ("in_progress", "In Progress"), ("resolved", "Resolved"), ("escalated", "Escalated")):
        fig.add_trace(
            go.Scatter(
                x=days, y=[d[key] for d in data["status_series"]], name=label,
                mode="lines", stackgroup="one",
                line=dict(width=0.5, color=_STACK_COLORS[key]),
                fillcolor=_STACK_COLORS[key], opacity=0.85,
                hovertemplate="%{x}<br>%{fullData.name}: %{y}<extra></extra>",
            )
        )
    fig.update_layout(yaxis_title="Incidents")
    return _style(fig, height=_FULL_CHART_HEIGHT)


def _priority_donut(data: dict) -> go.Figure:
    fig = go.Figure(
        go.Pie(
            labels=[p["priority"] for p in data["priority"]],
            values=[p["count"] for p in data["priority"]],
            hole=0.62,
            textinfo="label+percent",
            textposition="auto",
            insidetextorientation="horizontal",
            marker=dict(colors=[_PRIORITY_COLORS[p["priority"]] for p in data["priority"]], line=dict(color="#0b0f19", width=2)),
            hovertemplate="%{label}<br>%{value} incidents (%{percent})<extra></extra>",
        )
    )
    return _style(fig, height=_CHART_HEIGHT)


def _category_bar(data: dict) -> go.Figure:
    cats = [c["category"] for c in data["category"]]
    counts = [c["count"] for c in data["category"]]
    fig = go.Figure(
        go.Bar(
            x=counts, y=cats, orientation="h",
            marker=dict(color="#6366f1", line=dict(color="#0b0f19", width=1)),
            text=counts, textposition="outside",
            cliponaxis=False,
            hovertemplate="%{y}: %{x}<extra></extra>",
        )
    )
    fig.update_layout(xaxis_title="Incidents", margin=dict(l=130))
    return _style(fig, height=_CHART_HEIGHT, legend=False)


def _outcome_pie(data: dict) -> go.Figure:
    out = data["outcomes"]
    fig = go.Figure(
        go.Pie(
            labels=["AI Resolved", "Escalated", "Pending", "Manual Resolution"],
            values=[out["ai"], out["escalated"], out["pending"], out["manual"]],
            hole=0.55,
            textinfo="label+value",
            textposition="auto",
            insidetextorientation="horizontal",
            marker=dict(colors=["#34d399", "#f87171", "#94a3b8", "#a78bfa"], line=dict(color="#0b0f19", width=2)),
            hovertemplate="%{label}: %{value} (%{percent})<extra></extra>",
        )
    )
    return _style(fig, height=_CHART_HEIGHT)


def _agent_bar(data: dict) -> go.Figure:
    rows = data["agent_times"]
    if not rows:
        fig = go.Figure()
        fig.add_annotation(
            text="Analyze incidents to populate execution telemetry",
            x=0.5, y=0.5, xref="paper", yref="paper", showarrow=False,
            font=dict(color="#8fa3c0"),
        )
        return _style(fig, height=_CHART_HEIGHT, legend=False)
    names = [r["agent"] for r in rows]
    secs = [r["seconds"] for r in rows]
    fig = go.Figure(
        go.Bar(
            x=secs, y=names, orientation="h",
            marker=dict(color="#22d3ee", line=dict(color="#0b0f19", width=1)),
            text=[f"{s:.1f}s" for s in secs], textposition="outside",
            cliponaxis=False,
            hovertemplate="%{y}: %{x}s<extra></extra>",
        )
    )
    fig.update_layout(xaxis_title="Seconds", margin=dict(l=150))
    return _style(fig, height=_CHART_HEIGHT, legend=False)


def _confidence_gauge(value: float) -> go.Figure:
    fig = go.Figure(
        go.Indicator(
            mode="gauge+number",
            value=value,
            number={"font": {"color": "#22d3ee", "size": 34}},
            title={"text": "Average AI Confidence", "font": {"color": "#e6edf7", "size": 15}},
            gauge={
                "axis": {"range": [0, 1], "tickformat": ".0%", "tickcolor": "#8fa3c0"},
                "bar": {"color": "#22d3ee"},
                "bgcolor": "rgba(255,255,255,0.03)",
                "borderwidth": 1, "bordercolor": "#22304d",
                "steps": [
                    {"range": [0, 0.5], "color": "rgba(248,113,113,0.15)"},
                    {"range": [0.5, 0.8], "color": "rgba(251,191,36,0.15)"},
                    {"range": [0.8, 1.0], "color": "rgba(52,211,153,0.15)"},
                ],
                "threshold": {"line": {"color": "#34d399", "width": 3}, "thickness": 0.8, "value": 0.85},
            },
        )
    )
    fig.update_layout(height=_CHART_HEIGHT, margin=dict(t=90, b=60, l=10, r=10))
    return _style(fig, height=_CHART_HEIGHT, legend=False)


def _confidence_histogram(data: dict) -> go.Figure:
    buckets = data["confidence_buckets"]
    if not buckets:
        fig = go.Figure()
        fig.add_annotation(
            text="No confidence samples yet",
            x=0.5, y=0.5, xref="paper", yref="paper", showarrow=False,
            font=dict(color="#8fa3c0"),
        )
        return _style(fig, height=_CHART_HEIGHT, legend=False)
    fig = go.Figure(
        go.Bar(
            x=[b["range"] for b in buckets], y=[b["count"] for b in buckets],
            marker=dict(color="#34d399", line=dict(color="#0b0f19", width=1)),
            text=[b["count"] for b in buckets], textposition="outside",
            cliponaxis=False,
            hovertemplate="%{x}<br>Runs: %{y}<extra></extra>",
        )
    )
    fig.update_layout(xaxis_title="Confidence bucket", yaxis_title="Runs")
    return _style(fig, height=_CHART_HEIGHT, legend=False)


def _automation_cards(auto: dict) -> None:
    total = max(1, auto["successful"] + auto["failed"] + auto["skipped"])
    items = [
        ("✅", "Successful", auto["successful"], "#34d399"),
        ("❌", "Failed", auto["failed"], "#f87171"),
        ("⏭️", "Skipped", auto["skipped"], "#94a3b8"),
        ("🚨", "Escalated", auto["escalated"], "#fbbf24"),
    ]
    html = ['<div class="auto-grid">']
    for icon, label, count, color in items:
        pct = count / total * 100 if label != "Escalated" else (count / max(1, auto["successful"] + auto["escalated"]) * 100)
        html.append(
            f'<div class="auto-card">'
            f'<div class="auto-head"><span>{icon} {label}</span><b>{count}</b></div>'
            f'<div class="auto-bar"><div style="width:{min(100, pct):.0f}%;'
            f'background:linear-gradient(90deg,{color}55,{color})"></div></div>'
            f'</div>'
        )
    html.append("</div>")
    st.markdown("".join(html), unsafe_allow_html=True)


def _business_cards(biz: dict) -> None:
    cards = [
        ("⏱️", "Estimated MTTR Reduction", f"{biz['mttr_reduction_pct']:.0%}",
         f"{biz['mttr_gain_minutes']:.0f} min faster than the {biz['baseline_mttr_minutes']:.0f} min manual baseline"),
        ("💼", "Engineer Hours Saved", f"{biz['engineer_hours_saved']:.0f}h",
         "AI pipeline time deducted from manual effort"),
        ("🎯", "AI Assisted Resolutions", str(biz["ai_assisted_resolutions"]),
         "Incidents resolved by AI without escalation"),
        ("📚", "Knowledge Reuse Rate", f"{biz['knowledge_reuse_rate']:.0%}",
         "Runs that retrieved relevant runbooks/SOPs/tickets"),
        ("🤖", "Automation Success", f"{biz['automation_success_rate']:.0%}",
         "Automated remediation steps that passed"),
        ("💰", "Cost Savings (Estimated)", f"${biz['cost_savings_usd']:,.0f}",
         "Engineer hours saved × blended $85/hr rate"),
    ]
    html = ['<div class="ekpi-row">']
    for icon, label, value, desc in cards:
        html.append(
            f'<div class="ekpi biz"><div class="ekpi-icon">{icon}</div>'
            f'<div class="ekpi-label">{label}</div>'
            f'<div class="ekpi-value">{value}</div>'
            f'<div class="ekpi-desc">{desc}</div></div>'
        )
    html.append("</div>")
    st.markdown("".join(html), unsafe_allow_html=True)


def _impact_panel() -> None:
    impacts = [
        ("⚡", "Faster incident resolution", "MTTR pulled toward minutes by agent-driven triage"),
        ("🛠️", "Reduced support workload", "L1 engineers skip repetitive troubleshooting"),
        ("📈", "Improved engineer productivity", "Agent-built RCA + work notes free up time"),
        ("🧠", "Better knowledge utilization", "RAG surfaces runbooks, SOPs and past tickets"),
        ("💰", "Lower operational costs", "Fewer escalations, faster closures, less downtime"),
    ]
    st.markdown("### Business Impact")
    st.markdown('<div class="impact-grid">', unsafe_allow_html=True)
    for icon, title, desc in impacts:
        st.markdown(
            f'<div class="impact"><div class="impact-icon">{icon}</div>'
            f"<div><b>{title}</b><br/><span class='impact-desc'>{desc}</span></div></div>",
            unsafe_allow_html=True,
        )
    st.markdown("</div>", unsafe_allow_html=True)


def _build_pdf(data: dict, rows: list[dict]) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    def clean(v) -> str:
        return str(v).encode("latin-1", "replace").decode("latin-1")

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), rightMargin=40, leftMargin=40, topMargin=40, bottomMargin=40)
    styles = getSampleStyleSheet()
    story = [Paragraph("PLM Commander - Executive Analytics", styles["Title"]),
             Paragraph(f"Generated {datetime.now().strftime('%d %b %Y %H:%M')} - derived from Mock ServiceNow and AI run history", styles["Normal"]),
             Spacer(1, 14)]

    kpi_rows = [[Paragraph("Metric", styles["Heading6"]), "Current", "Previous", "Change"]]
    for k in data["kpis"]:
        kpi_rows.append([clean(k["label"]), k["fmt"].format(k["value"]), k["fmt"].format(k["previous"]), f'{k["pct"]:+.1f}%'])
    t = Table(kpi_rows, colWidths=[260, 110, 110, 110])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#22304d")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#44506a")),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(t)
    story.append(Spacer(1, 16))

    biz = data["business"]
    biz_rows = [[Paragraph("Business Impact", styles["Heading6"]), "Value"],
                ["Estimated MTTR Reduction", f"{biz['mttr_reduction_pct']:.0%}"],
                ["Engineer Hours Saved", f"{biz['engineer_hours_saved']:.0f}h"],
                ["AI Assisted Resolutions", str(biz["ai_assisted_resolutions"])],
                ["Knowledge Reuse Rate", f"{biz['knowledge_reuse_rate']:.0%}"],
                ["Cost Savings (Estimated)", f"${biz['cost_savings_usd']:,.0f}"]]
    t2 = Table(biz_rows, colWidths=[260, 140])
    t2.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#44506a")),
                            ("FONTSIZE", (0, 0), (-1, -1), 9)]))
    story.append(t2)
    story.append(Spacer(1, 16))

    if rows:
        head = ["Incident", "Priority", "Category", "Team", "Status", "Resolution", "Confidence", "Exec (s)"]
        table_rows = [head]
        for r in rows:
            conf = r["AI_Resolution_Confidence"]
            table_rows.append([
                clean(r["Incident"]), r["Priority"], clean(r["Category"]), clean(r["Assigned_Team"]),
                r["Status"], r["Resolution"], (f"{conf:.0%}" if conf != "" else ""),
                (f'{r["Execution_Seconds"]:.1f}' if r["Execution_Seconds"] != "" else ""),
            ])
        t3 = Table(table_rows, repeatRows=1)
        t3.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#22304d")),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#44506a")),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
        ]))
        story.append(t3)

    doc.build(story)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Main render
# ---------------------------------------------------------------------------
_RANGE_KEY = "an_range"
_PRIO_KEY = "an_prios"
_CAT_KEY = "an_cats"
_STATUS_KEY = "an_statuses"
_TEAM_KEY = "an_teams"
_START_KEY = "an_cust_start"
_END_KEY = "an_cust_end"


def render() -> None:
    render_header()
    incidents = get_incidents()
    results = completed_runs()
    ss = st.session_state

    st.markdown("### Executive Analytics")
    st.caption(
        "Operational performance and AI impact derived live from the shared Mock ServiceNow "
        "repository and recorded AI run history."
    )

    today = date.today()
    cats = sorted({i.category for i in incidents})
    statuses = sorted({i.state.value for i in incidents})
    teams = sorted({i.assignment_group for i in incidents})
    prios = ["P1", "P2", "P3", "P4"]

    if _RANGE_KEY not in ss:
        ss[_RANGE_KEY] = "Last 30 Days"
    if _PRIO_KEY not in ss:
        ss[_PRIO_KEY] = prios
    if _CAT_KEY not in ss:
        ss[_CAT_KEY] = cats
    if _STATUS_KEY not in ss:
        ss[_STATUS_KEY] = statuses
    if _TEAM_KEY not in ss:
        ss[_TEAM_KEY] = teams
    if _START_KEY not in ss:
        ss[_START_KEY] = today - timedelta(days=29)
    if _END_KEY not in ss:
        ss[_END_KEY] = today

    # ------------------------------------------------------------- filters
    f = st.columns([1.4, 1.3, 1.6, 1.7, 1.9, 1.2])
    with f[0]:
        preset = st.radio("Range", ["Today", "Last 7 Days", "Last 30 Days", "Custom"], key=_RANGE_KEY, horizontal=False)
    with f[1]:
        st.multiselect("Priority", prios, key=_PRIO_KEY)
    with f[2]:
        st.multiselect("Category", cats, key=_CAT_KEY)
    with f[3]:
        st.multiselect("Status", statuses, key=_STATUS_KEY)
    with f[4]:
        st.multiselect("Assigned Team", teams, key=_TEAM_KEY)
    with f[5]:
        st.write("")
        st.write("")
        if st.button("⟳ Refresh", width="stretch"):
            st.rerun()
        if st.button("Reset Filters", width="stretch"):
            for k in (_RANGE_KEY, _PRIO_KEY, _CAT_KEY, _STATUS_KEY, _TEAM_KEY, _START_KEY, _END_KEY):
                ss.pop(k, None)
            st.rerun()

    if preset == "Custom":
        d1, d2 = st.columns(2)
        with d1:
            st.date_input("From", key=_START_KEY)
        with d2:
            st.date_input("To", key=_END_KEY)
        start, end = ss[_START_KEY], ss[_END_KEY]
    elif preset == "Today":
        start = end = today
    elif preset == "Last 7 Days":
        start, end = today - timedelta(days=6), today
    else:
        start, end = today - timedelta(days=29), today

    auto_refresh = st.toggle("Live auto-refresh (updates while agents run)")
    if auto_refresh:
        run = get_run()
        if run and run.get("status") == "running":
            polls = ss.get("_an_poll", 0) + 1
            ss["_an_poll"] = polls
            if polls < 90:
                with st.spinner("Analysis in progress - dashboard updating live…"):
                    time.sleep(0.6)
                st.rerun()
        else:
            st.caption(f"🟢 Live mode - last refresh {datetime.now().strftime('%H:%M:%S')}")

    data = build_dashboard(
        incidents, results,
        start=start, end=end,
        priorities=set(ss[_PRIO_KEY]), categories=set(ss[_CAT_KEY]),
        statuses=set(ss[_STATUS_KEY]), teams=set(ss[_TEAM_KEY]),
    )

    # --------------------------------------------------------- exports
    rows = export_rows(
        incidents, results,
        start=start, end=end,
        priorities=set(ss[_PRIO_KEY]), categories=set(ss[_CAT_KEY]),
        statuses=set(ss[_STATUS_KEY]), teams=set(ss[_TEAM_KEY]),
    )
    e1, e2, e3 = st.columns(3)
    with e1:
        if rows:
            df_csv = pd.DataFrame(rows)
            st.download_button("📥 Export CSV", data=df_csv.to_csv(index=False),
                               file_name="plm_commander_analytics.csv", mime="text/csv", width="stretch")
    with e2:
        if st.button("📄 Export PDF", width="stretch"):
            st.download_button("📄 Download PDF", data=_build_pdf(data, rows),
                               file_name="plm_commander_analytics.pdf", mime="application/pdf", width="stretch")
    with e3:
        st.caption(f"Showing {data['total']} incidents • {data['analyzed']} AI runs")

    # ----------------------------------------------------- 1. Executive KPIs
    _section("1 · Executive KPIs", "Current vs previous-period baseline, with recent trend")
    _kpi_cards(data["kpis"])

    # ------------------------------------------------- 2. Operational analytics
    _section("2 · Operational Analytics", "Incident volume, status, priority, category and outcome")

    # Large chart spans the full page width.
    _chart_card(
        "Incident Status Over Time",
        "Stacked open / in-progress / resolved / escalated incidents per day",
        _status_area(data),
        footer=f"Days tracked: {len(data['status_series'])}",
        height=_FULL_CHART_HEIGHT,
    )

    c1, c2 = st.columns(2, gap="large")
    with c1:
        _chart_card(
            "Incident Trend",
            "Incidents created per day",
            _trend_chart(data),
            footer=f"Total incidents: {data['total']}",
            height=_CHART_HEIGHT,
        )
    with c2:
        _chart_card(
            "Resolution Outcomes",
            "How closed incidents were resolved (AI vs manual vs escalated)",
            _outcome_pie(data),
            footer=f"{data['outcomes']['ai']} AI-resolved · {data['outcomes']['escalated']} escalated",
            height=_CHART_HEIGHT,
        )

    c1, c2 = st.columns(2, gap="large")
    with c1:
        _chart_card(
            "Incident Distribution by Priority",
            "Share of the queue by severity",
            _priority_donut(data),
            footer="P1 = highest severity",
            height=_CHART_HEIGHT,
        )
    with c2:
        _chart_card(
            "Incident Category Distribution",
            "Incidents by product / category",
            _category_bar(data),
            footer=f"{len(data['category'])} categories",
            height=_CHART_HEIGHT,
        )

    # ------------------------------------------------- 3. AI performance
    _section("3 · AI Performance Dashboard", "Agent telemetry, confidence, retrieval and automation")

    c1, c2 = st.columns([1.15, 1], gap="large")
    with c1:
        _chart_card(
            "Agent Execution Times",
            "Total seconds spent per pipeline agent",
            _agent_bar(data),
            footer=f"{len(data['agent_times'])} agents instrumented" if data["agent_times"] else "No runs recorded yet",
            height=_CHART_HEIGHT,
        )
    with c2:
        _chart_card(
            "Average AI Confidence",
            "Mean confidence of completed analyses",
            _confidence_gauge(data["confidence_avg"]),
            footer=f"{data['confidence_avg']:.0%} across {data['analyzed']} AI runs",
            height=_CHART_HEIGHT,
        )

    _chart_card(
        "AI Confidence Distribution",
        "Runs per confidence bucket",
        _confidence_histogram(data),
        footer=f"{data['analyzed']} AI runs analyzed",
        height=_CHART_HEIGHT,
    )

    kn = data["knowledge"]
    _metric_cards([
        ("📄", "Documents Retrieved", str(kn["documents_retrieved"])),
        ("🎯", "Average Similarity", f"{kn['average_similarity']:.0%}"),
        ("⚡", "Avg Retrieval Time", f"{kn['retrieval_ms']:.0f} ms"),
        ("📘", "Most Accessed Runbook", kn["most_accessed_runbook"] if len(kn["most_accessed_runbook"]) <= 28 else kn["most_accessed_runbook"][:25] + "…"),
        ("📗", "Most Accessed SOP", kn["most_accessed_sop"] if len(kn["most_accessed_sop"]) <= 28 else kn["most_accessed_sop"][:25] + "…"),
        ("🗂️", "Top Knowledge Source", kn["top_source"]),
    ])
    st.markdown("### Automation Outcomes")
    _automation_cards(data["automation"])

    # -------------------------------------------- 4. Recent incident activity
    _section("4 · Recent Incident Activity", "Click a row to open the Incident Details page")
    if rows:
        df = pd.DataFrame(rows).sort_values("Last_Updated", ascending=False)
        df_display = pd.DataFrame({
            "Incident": df["Incident"],
            "Priority": df["Priority"],
            "Category": df["Category"],
            "Assigned Team": df["Assigned_Team"],
            "Status": df["Status"],
            "Resolution": df["Resolution"],
            "Confidence": df["AI_Resolution_Confidence"].apply(lambda v: f"{v:.0%}" if v != "" else "—"),
            "Execution Time": df["Execution_Seconds"].apply(lambda v: f"{v:.1f}s" if v != "" else "—"),
            "Last Updated": df["Last_Updated"].str[:16].str.replace("T", " "),
        })
        ev = st.dataframe(
            df_display, hide_index=True, width="stretch",
            on_select="rerun", selection_mode="single-row", key="an_recent",
        )
        if ev and ev.selection.rows:
            idx = ev.selection.rows[0]
            number = str(df_display.iloc[idx]["Incident"])
            if ss.get("_an_last") != number:
                ss["_an_last"] = number
                ss["selected_incident"] = number
                set_page("Incident Details")
    else:
        st.info("No incidents match the current filters.")

    # -------------------------------------------------- 5. Business impact
    _section("5 · Business Insights", "Value delivered to the support organization")
    _business_cards(data["business"])
    _impact_panel()
