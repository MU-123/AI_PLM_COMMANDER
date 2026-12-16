"""Executive Analytics Center.

A fully data-driven enterprise operations dashboard (ServiceNow Performance
Analytics / Grafana feel). Every KPI, chart, table and insight is derived live
from the Mock ServiceNow repository and the recorded AI run history - nothing
is hardcoded, and every completed incident updates the whole page.
"""

from __future__ import annotations

import io
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from plm_commander.services.analytics import build_dashboard, export_rows
from plm_commander.services.synthetic_data import SyntheticDataStore
from ui.common import completed_runs, get_incidents, render_header, set_page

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
        return ""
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
        value = card["fmt"].format(card["value"]) if card["available"] else "—"
        if card["pct"] is not None:
            arrow = "▲" if card["up"] else "▼"
            trend = f"{arrow} {card['pct']:+.1f}%"
            trend_cls = "good" if card["good"] else "bad"
        elif card["previous"] is not None and card["change"] is not None:
            trend = f"{card['change']:+.2f} absolute"
            trend_cls = "neutral"
        else:
            trend = "No prior-period baseline"
            trend_cls = "neutral"
        prev = (
            card["fmt"].format(card["previous"])
            if card["previous"] is not None
            else "—"
        )
        spark_color = "#34d399" if card.get("good") else "#60a5fa"
        html.append(
            f'<div class="ekpi">'
            f'<div class="ekpi-top"><span class="ekpi-icon">{_ICONS.get(card["key"], "📊")}</span>'
            f'<span class="ekpi-label">{card["label"]}</span></div>'
            f'<div class="ekpi-value">{value}</div>'
            f'<div class="ekpi-spark">{_sparkline(card.get("spark", []), spark_color)}</div>'
            f'<div class="ekpi-trend {trend_cls}">{trend} '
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
    trend = data.get("selected_trend", [])
    days = [d.get("period", d.get("day", "")) for d in trend]
    counts = [d["count"] for d in trend]
    fig = go.Figure()
    if not trend:
        fig.add_annotation(
            text="No incident creation data for this selection",
            x=0.5, y=0.5, xref="paper", yref="paper", showarrow=False,
            font=dict(color="#8fa3c0"),
        )
        return _style(fig, height=_FULL_CHART_HEIGHT, legend=False)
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
    if not days:
        fig.add_annotation(
            text="No incident status data for this selection",
            x=0.5, y=0.5, xref="paper", yref="paper", showarrow=False,
            font=dict(color="#8fa3c0"),
        )
        return _style(fig, height=_FULL_CHART_HEIGHT, legend=False)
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
    rows = [item for item in data["priority"] if item["count"]]
    if not rows:
        fig = go.Figure()
        fig.add_annotation(
            text="No priority data for this selection",
            x=0.5, y=0.5, xref="paper", yref="paper", showarrow=False,
            font=dict(color="#8fa3c0"),
        )
        return _style(fig, height=_CHART_HEIGHT, legend=False)
    fig = go.Figure(
        go.Pie(
            labels=[p["priority"] for p in rows],
            values=[p["count"] for p in rows],
            hole=0.62,
            textinfo="label+percent",
            textposition="auto",
            insidetextorientation="horizontal",
            marker=dict(colors=[_PRIORITY_COLORS[p["priority"]] for p in rows], line=dict(color="#0b0f19", width=2)),
            hovertemplate="%{label}<br>%{value} incidents (%{percent})<extra></extra>",
        )
    )
    return _style(fig, height=_CHART_HEIGHT)


def _status_donut(data: dict) -> go.Figure:
    rows = [item for item in data["status_distribution"] if item["count"]]
    if not rows:
        fig = go.Figure()
        fig.add_annotation(
            text="No status data for this selection",
            x=0.5, y=0.5, xref="paper", yref="paper", showarrow=False,
            font=dict(color="#8fa3c0"),
        )
        return _style(fig, height=_CHART_HEIGHT, legend=False)
    colors = {
        "Open": _STACK_COLORS["open"],
        "In Progress": _STACK_COLORS["in_progress"],
        "Resolved": _STACK_COLORS["resolved"],
        "Escalated": _STACK_COLORS["escalated"],
    }
    return _style(
        go.Figure(
            go.Pie(
                labels=[row["status"] for row in rows],
                values=[row["count"] for row in rows],
                hole=0.58,
                textinfo="label+value",
                marker=dict(
                    colors=[colors[row["status"]] for row in rows],
                    line=dict(color="#0b0f19", width=2),
                ),
                hovertemplate="%{label}: %{value} incidents (%{percent})<extra></extra>",
            )
        ),
        height=_CHART_HEIGHT,
    )


def _category_bar(data: dict) -> go.Figure:
    cats = [c["category"] for c in data["category"]]
    counts = [c["count"] for c in data["category"]]
    if not cats:
        fig = go.Figure()
        fig.add_annotation(
            text="No category data for this selection",
            x=0.5, y=0.5, xref="paper", yref="paper", showarrow=False,
            font=dict(color="#8fa3c0"),
        )
        return _style(fig, height=_CHART_HEIGHT, legend=False)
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
    if not sum(out.values()):
        fig = go.Figure()
        fig.add_annotation(
            text="No resolution outcomes for this selection",
            x=0.5, y=0.5, xref="paper", yref="paper", showarrow=False,
            font=dict(color="#8fa3c0"),
        )
        return _style(fig, height=_CHART_HEIGHT, legend=False)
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


def _event_count_chart(rows: list[dict], title: str, color: str) -> go.Figure:
    fig = go.Figure()
    if not rows:
        fig.add_annotation(
            text=f"No {title.lower()} recorded for this selection",
            x=0.5, y=0.5, xref="paper", yref="paper", showarrow=False,
            font=dict(color="#8fa3c0"),
        )
        return _style(fig, height=_CHART_HEIGHT, legend=False)
    fig.add_trace(
        go.Scatter(
            x=[row["day"] for row in rows],
            y=[row["count"] for row in rows],
            mode="lines+markers",
            name=title,
            line=dict(color=color, width=3),
            hovertemplate="%{x}<br>%{y} incidents<extra></extra>",
        )
    )
    fig.update_layout(yaxis_title="Incidents")
    return _style(fig, height=_CHART_HEIGHT, legend=False)


def _team_workload_chart(data: dict) -> go.Figure:
    rows = data["team_workload"]
    fig = go.Figure()
    if not rows:
        fig.add_annotation(
            text="No team workload for this selection",
            x=0.5, y=0.5, xref="paper", yref="paper", showarrow=False,
            font=dict(color="#8fa3c0"),
        )
        return _style(fig, height=_CHART_HEIGHT, legend=False)
    for key, label, color in (
        ("open", "Open", "#64748b"),
        ("in_progress", "In Progress", "#fbbf24"),
        ("resolved", "Resolved", "#34d399"),
        ("escalated", "Escalated", "#f87171"),
    ):
        fig.add_trace(
            go.Bar(
                x=[row["team"] for row in rows],
                y=[row[key] for row in rows],
                name=label,
                marker_color=color,
            )
        )
    fig.update_layout(barmode="stack", yaxis_title="Incidents")
    return _style(fig, height=_CHART_HEIGHT)


def _aging_chart(data: dict) -> go.Figure:
    rows = data["backlog_aging"]
    if not data["total"]:
        fig = go.Figure()
        fig.add_annotation(
            text="No backlog records for this selection",
            x=0.5, y=0.5, xref="paper", yref="paper", showarrow=False,
            font=dict(color="#8fa3c0"),
        )
        return _style(fig, height=_CHART_HEIGHT, legend=False)
    fig = go.Figure(
        go.Bar(
            x=[row["count"] for row in rows],
            y=[row["age"] for row in rows],
            orientation="h",
            marker_color="#fbbf24",
            text=[row["count"] for row in rows],
            textposition="outside",
            cliponaxis=False,
        )
    )
    fig.update_layout(xaxis_title="Unresolved incidents")
    return _style(fig, height=_CHART_HEIGHT, legend=False)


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
        ("▶️", "AI Runs", str(biz["ai_runs"]), "Persisted analysis records"),
        ("✅", "Verified AI Resolutions", str(biz["verified_ai_resolutions"]),
         f"Of {biz['verified_outcomes']} verified outcomes"),
        ("🎯", "AI Resolution Accuracy", f"{biz['ai_resolution_accuracy']:.0%}" if biz["accuracy_available"] else "—",
         "Verified resolutions divided by verified outcomes"),
        ("📚", "Knowledge Reuse Rate", f"{biz['knowledge_reuse_rate']:.0%}" if biz["knowledge_reuse_available"] else "—",
         "Runs with retrieved knowledge evidence"),
        ("🤖", "Automation Success", f"{biz['automation_success_rate']:.0%}" if biz["automation_available"] else "—",
         f"Of {biz['automation_attempted']} attempted steps"),
        ("⏱️", "Average AI Execution", f"{biz['average_execution_seconds']:.1f}s" if biz["average_execution_available"] else "—",
         "Mean duration from recorded AI runs"),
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


def _build_pdf(data: dict, rows: list[dict]) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    def clean(value) -> str:
        text = str(value).encode("latin-1", "replace").decode("latin-1")
        return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        rightMargin=35,
        leftMargin=35,
        topMargin=35,
        bottomMargin=35,
        pageCompression=0,
    )
    styles = getSampleStyleSheet()
    table_style = ParagraphStyle(
        "AnalyticsTable",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=7,
        leading=8,
    )
    story = [
        Paragraph("SupportPilot - Executive Analytics", styles["Title"]),
        Paragraph(
            "Generated "
            + datetime.now(timezone.utc).strftime("%d %b %Y %H:%M UTC")
            + " from the selected incident, AI run, and MCP execution records.",
            styles["Normal"],
        ),
        Spacer(1, 10),
    ]

    filter_values = data["filters"]
    date_range = (
        f"{filter_values['start'] or 'All available dates'} to "
        f"{filter_values['end'] or 'All available dates'}"
    )
    selected_filters = (
        f"Priority: {', '.join(filter_values['priorities']) or 'All'} | "
        f"Category: {', '.join(filter_values['categories']) or 'All'} | "
        f"Status: {', '.join(filter_values['statuses']) or 'All'} | "
        f"Team: {', '.join(filter_values['teams']) or 'All'}"
    )
    story.extend(
        [
            Paragraph(f"Date range: {clean(date_range)}", styles["Normal"]),
            Paragraph(clean(selected_filters), styles["Normal"]),
            Spacer(1, 12),
        ]
    )

    def add_table(title: str, headers: list[str], values: list[list[object]]) -> None:
        story.append(Paragraph(clean(title), styles["Heading2"]))
        if not values:
            values = [["No records for this selection"]]
            headers = ["Result"]
        body = [
            [Paragraph(clean(value), styles["Heading6"]) for value in headers]
        ]
        body.extend(
            [
                [Paragraph(clean(value), table_style) for value in row]
                for row in values
            ]
        )
        table = Table(body, repeatRows=1, hAlign="LEFT")
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#22304d")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#44506a")),
                    ("FONTSIZE", (0, 0), (-1, -1), 7),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        story.extend([table, Spacer(1, 10)])

    kpi_rows = []
    for metric in data["kpis"]:
        value = (
            metric["fmt"].format(metric["value"])
            if metric["available"]
            else "Not available"
        )
        previous = (
            metric["fmt"].format(metric["previous"])
            if metric["previous"] is not None
            else "No comparison period"
        )
        change = (
            f"{metric['pct']:+.1f}%"
            if metric["pct"] is not None
            else (
                f"{metric['change']:+.2f} absolute"
                if metric["change"] is not None
                else "—"
            )
        )
        kpi_rows.append([metric["label"], value, previous, change])
    add_table("Executive KPIs and historical comparison", ["Metric", "Current", "Previous", "Change"], kpi_rows)

    trend_rows = []
    for row in data["trend_daily"]:
        day = row["period"]
        resolutions = next(
            (item["count"] for item in data["resolution_trend"] if item["day"] == day),
            0,
        )
        escalations = next(
            (item["count"] for item in data["escalation_trend"] if item["day"] == day),
            0,
        )
        trend_rows.append([day, row["count"], resolutions, escalations])
    add_table(
        "Daily incident, resolution and escalation trends",
        ["Date", "Created", "Resolved", "Escalated"],
        trend_rows,
    )
    add_table(
        "Incident status distribution",
        ["Status", "Incidents"],
        [
            [row["status"], row["count"]]
            for row in data["status_distribution"]
            if row["count"]
        ],
    )
    add_table(
        "Priority distribution",
        ["Priority", "Incidents"],
        [[row["priority"], row["count"]] for row in data["priority"] if row["count"]],
    )
    add_table(
        "Category distribution",
        ["Category", "Incidents"],
        [[row["category"], row["count"]] for row in data["category"]],
    )
    add_table(
        "Assigned team workload",
        ["Team", "Total", "Open", "In progress", "Resolved", "Escalated"],
        [
            [
                row["team"],
                row["total"],
                row["open"],
                row["in_progress"],
                row["resolved"],
                row["escalated"],
            ]
            for row in data["team_workload"]
        ],
    )

    ai = data["ai"]
    mcp = data["mcp"]
    add_table(
        "AI and MCP performance",
        ["Metric", "Value"],
        [
            ["AI runs", ai["total"]],
            ["Successful AI analyses", ai["successful"]],
            ["Failed AI analyses", ai["failed"]],
            ["Escalated AI runs", ai["escalated"]],
            ["Verified AI resolutions", ai["verified_resolved"]],
            ["AI resolution accuracy", f"{ai['resolution_accuracy']:.1%} of {ai['verified_outcomes']} verified outcomes"],
            ["Average AI execution time", f"{ai['average_execution_seconds']:.2f} seconds"],
            ["Automation", f"{data['automation']['successful']} successful / {data['automation']['failed']} failed / {data['automation']['skipped']} skipped"],
            ["MCP executions", mcp["total"]],
            ["MCP success rate", f"{mcp['success_rate']:.1%} ({mcp['successful']} successful, {mcp['failed']} failed)"],
        ],
    )
    add_table(
        "Agent effectiveness",
        ["Agent", "Attempts", "Completed", "Failed", "Completion rate"],
        [
            [
                row["agent"],
                row["attempts"],
                row["completed"],
                row["failed"],
                f"{row['success_rate']:.1%}",
            ]
            for row in data["agent_effectiveness"]
        ],
    )
    add_table(
        "Root cause and resolution analysis",
        ["Evidence", "Occurrences"],
        [
            *[
                [f"Root cause: {row['root_cause']}", row["count"]]
                for row in data["root_cause"]["root_causes"]
            ],
            *[
                [f"PLM module: {row['module']}", row["count"]]
                for row in data["root_cause"]["modules"]
            ],
            *[
                [f"Recommended resolution: {row['resolution']}", row["count"]]
                for row in data["root_cause"]["recommendations"]
            ],
            *[
                [f"Application error: {row['error']}", row["count"]]
                for row in data["root_cause"]["errors"]
            ],
        ],
    )
    remediation = data["root_cause"]["remediation"]
    add_table(
        "Resolution and escalation statistics",
        ["Measure", "Count"],
        [
            ["AI-verified resolutions", data["outcomes"]["ai"]],
            ["Resolved without AI verification", data["outcomes"]["manual"]],
            ["Escalated incidents", data["outcomes"]["escalated"]],
            ["Unresolved incidents", data["outcomes"]["pending"]],
            ["Successful verified remediation outcomes", remediation["successful"]],
            ["Failed remediation outcomes", remediation["failed"]],
            ["Remediation outcomes not verified", remediation["unverified"]],
            ["Unresolved backlog", data["backlog"]],
            ["SLA data available", "Yes" if data["sla"]["available"] else "No"],
        ],
    )

    detail_rows = [
        [
            row["Incident"],
            row["Created"][:16].replace("T", " "),
            row["Priority"],
            row["Category"],
            row["Assigned_Team"],
            row["Status"],
            row["Resolution_Outcome"],
            row["Root_Cause"],
        ]
        for row in rows
    ]
    add_table(
        "Incident details and AI/RCA references",
        ["Incident", "Created", "Priority", "Category", "Team", "Status", "Outcome", "Root cause"],
        detail_rows,
    )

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
    ss = st.session_state

    st.markdown("### Executive Analytics")
    st.caption(
        "Metrics use persistent incidents, saved AI runs, recorded MCP calls, and their verified outcomes."
    )

    today = datetime.now(timezone.utc).date()
    cats = sorted({i.category for i in incidents})
    statuses = sorted({i.state.value for i in incidents})
    teams = sorted({i.assignment_group for i in incidents})
    prios = ["P1", "P2", "P3", "P4"]
    default_range = (
        "Last 30 Days"
        if any(
            today - timedelta(days=29)
            <= (
                i.created_at.replace(tzinfo=timezone.utc)
                if i.created_at.tzinfo is None
                else i.created_at.astimezone(timezone.utc)
            ).date()
            <= today
            for i in incidents
        )
        else "All Time"
    )

    if _RANGE_KEY not in ss:
        ss[_RANGE_KEY] = default_range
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
    ss[_PRIO_KEY] = [value for value in ss[_PRIO_KEY] if value in prios]
    ss[_CAT_KEY] = [value for value in ss[_CAT_KEY] if value in cats]
    ss[_STATUS_KEY] = [value for value in ss[_STATUS_KEY] if value in statuses]
    ss[_TEAM_KEY] = [value for value in ss[_TEAM_KEY] if value in teams]

    # ------------------------------------------------------------- filters
    f = st.columns([1.35, 1.15, 1.45, 1.55, 1.8, 1.1, 1.3])
    with f[0]:
        preset = st.radio(
            "Range",
            ["All Time", "Today", "Last 7 Days", "Last 30 Days", "Custom"],
            key=_RANGE_KEY,
        )
    with f[1]:
        st.multiselect("Priority", prios, key=_PRIO_KEY)
    with f[2]:
        st.multiselect("Category", cats, key=_CAT_KEY)
    with f[3]:
        st.multiselect("Status", statuses, key=_STATUS_KEY)
    with f[4]:
        st.multiselect("Assigned Team", teams, key=_TEAM_KEY)
    with f[5]:
        trend_group = st.selectbox(
            "Trend grouping",
            ["daily", "weekly", "monthly"],
            format_func=str.title,
            key="an_trend_group",
        )
    with f[6]:
        st.button("⟳ Refresh", width="stretch")
        st.button(
            "Reset Filters",
            width="stretch",
            on_click=_reset_filter_state,
            args=(default_range, prios, cats, statuses, teams, today),
        )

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
    elif preset == "Last 30 Days":
        start, end = today - timedelta(days=29), today
    else:
        start = end = None

    auto_refresh = st.toggle(
        "Live auto-refresh (every 2 seconds while enabled)",
        help="Reloads incident, AI run, and MCP records without blocking the page.",
    )
    if preset == "Custom" and start > end:
        st.warning("The custom start date must be on or before the end date.")
    if auto_refresh:
        st.caption("Live refresh is active. Turn it off to stop periodic data reads.")

    content = st.fragment(run_every=2.0 if auto_refresh else None)(
        _render_analytics_content
    )
    content(
        start=start,
        end=end,
        priorities=set(ss[_PRIO_KEY]) or None,
        categories=set(ss[_CAT_KEY]) or None,
        statuses=set(ss[_STATUS_KEY]) or None,
        teams=set(ss[_TEAM_KEY]) or None,
        trend_group=trend_group,
    )


def _reset_filter_state(
    default_range: str,
    priorities: list[str],
    categories: list[str],
    statuses: list[str],
    teams: list[str],
    today: date,
) -> None:
    st.session_state[_RANGE_KEY] = default_range
    st.session_state[_PRIO_KEY] = priorities
    st.session_state[_CAT_KEY] = categories
    st.session_state[_STATUS_KEY] = statuses
    st.session_state[_TEAM_KEY] = teams
    st.session_state[_START_KEY] = today - timedelta(days=29)
    st.session_state[_END_KEY] = today
    st.session_state["an_trend_group"] = "daily"


def _render_analytics_content(
    start: date | None,
    end: date | None,
    priorities: set[str] | None,
    categories: set[str] | None,
    statuses: set[str] | None,
    teams: set[str] | None,
    trend_group: str,
) -> None:
    incidents = get_incidents()
    results = completed_runs()
    mcp_records = SyntheticDataStore().mcp_executions()
    filters = {
        "priorities": priorities,
        "categories": categories,
        "statuses": statuses,
        "teams": teams,
    }
    data = build_dashboard(
        incidents,
        results,
        start=start,
        end=end,
        **filters,
        mcp_records=mcp_records,
    )
    rows = export_rows(
        incidents,
        results,
        start=start,
        end=end,
        **filters,
    )
    rows.sort(key=lambda row: row["Last_Updated"], reverse=True)
    data["selected_trend"] = data[f"trend_{trend_group}"]

    # Export artifacts use the exact same filtered snapshot as the dashboard.
    csv_columns = list(rows[0]) if rows else [
        "Incident", "Title", "Priority", "Category", "Status",
        "Assigned_Team", "Assigned_To", "Resolution_Outcome", "Created",
        "Last_Updated", "Resolved_At", "MTTR_Minutes", "AI_Run_Reference",
        "AI_Execution_Outcome", "AI_Resolution_Confidence",
        "AI_Verified_Resolution", "Root_Cause", "Recommended_Resolutions",
        "Primary_Log_Error", "Escalation_Team", "Escalation_Reason",
        "Remediation_Status", "Docs_Retrieved", "Automation_Steps",
        "Execution_Seconds",
    ]
    e1, e2, e3 = st.columns(3)
    with e1:
        st.download_button(
            "📥 Export CSV",
            data=pd.DataFrame(rows, columns=csv_columns).to_csv(index=False),
            file_name="supportpilot_analytics.csv",
            mime="text/csv",
            width="stretch",
        )
    with e2:
        st.download_button(
            "📄 Export PDF",
            data=_build_pdf(data, rows),
            file_name="supportpilot_analytics.pdf",
            mime="application/pdf",
            width="stretch",
        )
    with e3:
        st.caption(f"Showing {data['total']} incidents • {data['analyzed']} AI runs")

    _section("1 · Executive KPIs", "Actual values and measured previous-period comparisons")
    _kpi_cards(data["kpis"])

    comparison = data["comparison"]
    kpi_by_key = {item["key"]: item for item in data["kpis"]}
    previous_kpis = {key: item["previous"] for key, item in kpi_by_key.items()}
    comparison_rows = [
        {
            "Metric": "Incident count",
            "Current": data["total"],
            "Previous": comparison["incident_count"] if comparison["available"] else "—",
        },
        {
            "Metric": "Resolution rate",
            "Current": f"{data['resolution_rate']:.1%}",
            "Previous": (
                f"{comparison['resolution_rate']:.1%}"
                if comparison["available"] and comparison["incident_count"]
                else "No baseline"
            ),
        },
        {
            "Metric": "Average MTTR",
            "Current": (
                f"{kpi_by_key['mttr']['value']:.1f} min"
                if kpi_by_key["mttr"]["available"]
                else "Not available"
            ),
            "Previous": (
                f"{previous_kpis['mttr']:.1f} min"
                if previous_kpis["mttr"] is not None
                else "No baseline"
            ),
        },
        {
            "Metric": "Escalated incidents",
            "Current": data["escalated"],
            "Previous": (
                previous_kpis["escalated"]
                if previous_kpis["escalated"] is not None
                else "No baseline"
            ),
        },
        {
            "Metric": "AI resolution accuracy",
            "Current": (
                f"{data['ai']['resolution_accuracy']:.1%}"
                if data["ai"]["verified_outcomes"]
                else "Not verified"
            ),
            "Previous": (
                f"{comparison['ai']['resolution_accuracy']:.1%}"
                if comparison["available"]
                and comparison["ai"]["verified_outcomes"]
                else "No baseline"
            ),
        },
        {
            "Metric": "AI runs",
            "Current": data["ai"]["total"],
            "Previous": (
                comparison["ai"]["total"] if comparison["available"] else "No baseline"
            ),
        },
        {
            "Metric": "Automation success",
            "Current": (
                f"{data['automation']['success_rate']:.1%}"
                if data["automation"]["attempted"]
                else "No attempts"
            ),
            "Previous": (
                f"{comparison['automation']['success_rate']:.1%}"
                if comparison["available"]
                and comparison["automation"]["attempted"]
                else "No baseline"
            ),
        },
    ]
    st.dataframe(
        pd.DataFrame(comparison_rows).astype(str),
        hide_index=True,
        width="stretch",
    )

    _section("2 · Incident Analytics", "Creation cohorts, status, resolution, escalation, workload and backlog")
    _chart_card(
        "Incident Status by Creation Date",
        "Each incident is grouped by creation date and its current status; not a reconstructed historical snapshot.",
        _status_area(data),
        footer=f"Incidents in selected cohort: {data['total']}",
        height=_FULL_CHART_HEIGHT,
    )
    left, right = st.columns(2, gap="large")
    with left:
        _chart_card(
            f"Incident Trend ({trend_group})",
            "Actual records grouped by incident creation date",
            _trend_chart(data),
            footer=f"Total incidents: {data['total']}",
        )
    with right:
        _chart_card(
            "Current Incident Status Distribution",
            "Status counts reconcile to the filtered incident cohort",
            _status_donut(data),
        )
    left, right = st.columns(2, gap="large")
    with left:
        _chart_card(
            "Resolution Outcomes",
            "Verified AI resolution, unverified/manual resolution, escalation and unresolved",
            _outcome_pie(data),
        )
    with right:
        _chart_card(
            "Priority Distribution",
            "Selected incident records by stored priority",
            _priority_donut(data),
        )
    left, right = st.columns(2, gap="large")
    with left:
        _chart_card("Category Distribution", "Selected incident records by stored category", _category_bar(data))
    with right:
        _chart_card(
            "Incident Resolution Trend",
            "Recorded resolved_at dates for selected incident records",
            _event_count_chart(data["resolution_trend"], "Resolution events", "#34d399"),
        )
    left, right = st.columns(2, gap="large")
    with left:
        _chart_card(
            "Escalation Trend",
            "Only escalations with an explicit timestamp in incident history",
            _event_count_chart(data["escalation_trend"], "Escalations", "#f87171"),
        )
    with right:
        _chart_card("Assigned Team Workload", "Current workload by assigned team", _team_workload_chart(data))
    _chart_card("Incident Backlog Aging", "Current unresolved incidents by age", _aging_chart(data))
    if data["sla"]["available"]:
        rate = data["sla"]["rate"]
        st.metric(
            "SLA Compliance",
            f"{rate:.1%}" if rate is not None else "Not yet measurable",
            help=f"{data['sla']['measured']} incidents have a measured SLA outcome.",
        )
    else:
        st.info("SLA performance is unavailable: incident records contain no SLA target or due-date evidence.")

    _section("3 · AI and Automation Performance", "Execution completion is distinct from verified incident resolution")
    ai = data["ai"]
    _metric_cards(
        [
            ("▶️", "AI Runs", str(ai["total"])),
            ("✅", "Successful Analyses", str(ai["successful"])),
            ("❌", "Failed Analyses", str(ai["failed"])),
            ("🚨", "Escalated Runs", str(ai["escalated"])),
            ("🎯", "Verified Resolution Accuracy", f"{ai['resolution_accuracy']:.0%}" if ai["verified_outcomes"] else "—"),
            ("⏱️", "Average AI Execution", f"{ai['average_execution_seconds']:.2f}s" if ai["total"] else "—"),
        ]
    )
    left, right = st.columns([1.15, 1], gap="large")
    with left:
        _chart_card(
            "Agent Execution Times",
            "Recorded duration per pipeline agent",
            _agent_bar(data),
            footer=f"{len(data['agent_times'])} agents instrumented" if data["agent_times"] else "No runs recorded",
        )
    with right:
        if ai["verified_outcomes"]:
            _chart_card(
                "Average AI Confidence",
                "Recorded confidence across verification outcomes (not resolution accuracy)",
                _confidence_gauge(data["confidence_avg"]),
                footer=f"{data['confidence_avg']:.0%} across {ai['verified_outcomes']} verified outcomes",
            )
        else:
            st.info("AI confidence is unavailable until a run has a verification outcome.")
    _chart_card(
        "AI Confidence Distribution",
        "Verification confidence values from persisted runs",
        _confidence_histogram(data),
        footer=f"{ai['verified_outcomes']} verified outcomes",
    )
    kn = data["knowledge"]
    _metric_cards(
        [
            ("📄", "Documents Retrieved", str(kn["documents_retrieved"])),
            ("🎯", "Average Similarity", f"{kn['average_similarity']:.0%}"),
            ("⚡", "Average Retrieval Time", f"{kn['retrieval_ms']:.0f} ms"),
            ("📘", "Most Accessed Runbook", kn["most_accessed_runbook"]),
            ("📗", "Most Accessed SOP", kn["most_accessed_sop"]),
            ("🗂️", "Top Knowledge Source", kn["top_source"]),
        ]
    )
    st.markdown("### Automation Outcomes")
    if data["automation"]["attempted"]:
        _automation_cards(data["automation"])
    else:
        st.info("No automation steps have been attempted in the selected AI runs.")
    if data["agent_effectiveness"]:
        st.markdown("### Agent Effectiveness")
        st.dataframe(pd.DataFrame(data["agent_effectiveness"]), hide_index=True, width="stretch")
    else:
        st.info("Agent-level effectiveness is unavailable because no execution-state records were persisted.")

    mcp = data["mcp"]
    st.markdown("### MCP Tool Execution")
    _metric_cards(
        [
            ("🧰", "Tool Invocations", str(mcp["total"])),
            ("✅", "Successful", str(mcp["successful"])),
            ("❌", "Failed", str(mcp["failed"])),
            ("📈", "MCP Success Rate", f"{mcp['success_rate']:.0%}" if mcp["total"] else "—"),
            ("⏱️", "Average Tool Time", f"{mcp['average_duration_ms']:.0f} ms"),
            ("🔧", "Distinct Tools", str(len(mcp["tools"]))),
        ]
    )
    if mcp["tools"]:
        st.dataframe(pd.DataFrame(mcp["tools"]), hide_index=True, width="stretch")
    if mcp["history"]:
        mcp_table = [
            {
                "Server": item.get("server", ""),
                "Tool": item.get("tool", ""),
                "Success": item.get("success", False),
                "Duration (ms)": item.get("duration_ms", 0),
                "Timestamp": item.get("timestamp", ""),
                "Error": item.get("error", ""),
            }
            for item in mcp["history"]
        ]
        st.dataframe(pd.DataFrame(mcp_table), hide_index=True, width="stretch")
    else:
        st.info("No persisted or run-linked MCP tool invocations match the selected records.")

    _section("4 · Root Cause and Resolution Analytics", "Only recorded incident, RCA, log, verification and remediation evidence is counted")
    root = data["root_cause"]
    left, right = st.columns(2, gap="large")
    with left:
        st.markdown("### Most Frequent Root Causes")
        st.dataframe(pd.DataFrame(root["root_causes"]), hide_index=True, width="stretch")
        st.markdown("### Most Affected PLM Modules")
        st.dataframe(pd.DataFrame(root["modules"]), hide_index=True, width="stretch")
    with right:
        st.markdown("### Common Application Errors")
        st.dataframe(pd.DataFrame(root["errors"]), hide_index=True, width="stretch")
        st.markdown("### Recommended Resolutions")
        st.dataframe(pd.DataFrame(root["recommendations"]), hide_index=True, width="stretch")
    st.markdown("### Remediation and Escalation Outcomes")
    _metric_cards(
        [
            ("✅", "Verified Successful", str(root["remediation"]["successful"])),
            ("❌", "Failed", str(root["remediation"]["failed"])),
            ("❔", "Unverified Remediations", str(root["remediation"]["unverified"])),
            ("🚨", "Escalated Incidents", str(len(root["escalations"]))),
            ("🔁", "Repeat Root Causes", str(len(root["repeat_incidents"]))),
        ]
    )
    if root["escalations"]:
        st.dataframe(pd.DataFrame(root["escalations"]), hide_index=True, width="stretch")
    if root["repeat_incidents"]:
        st.dataframe(pd.DataFrame(root["repeat_incidents"]), hide_index=True, width="stretch")

    _section("5 · AI Execution History", "Latest persisted analysis per incident; resolution verification is reported separately")
    if data["ai_history"]:
        st.dataframe(pd.DataFrame(data["ai_history"]), hide_index=True, width="stretch")
    else:
        st.info("No persisted AI execution history matches the current filters.")

    _section("6 · Incident Activity and Detailed Report", "Incident identifiers and timestamps reconcile to Incident Management")
    if rows:
        df_display = pd.DataFrame(
            [
                {
                    "Incident": row["Incident"],
                    "Created": row["Created"],
                    "Last Updated": row["Last_Updated"],
                    "Priority": row["Priority"],
                    "Category": row["Category"],
                    "Assigned Team": row["Assigned_Team"],
                    "Status": row["Status"],
                    "Outcome": row["Resolution_Outcome"],
                    "AI Run": row["AI_Run_Reference"],
                    "Root Cause": row["Root_Cause"],
                }
                for row in rows
            ]
        )
        event = st.dataframe(
            df_display,
            hide_index=True,
            width="stretch",
            on_select="rerun",
            selection_mode="single-row",
            key="an_recent",
        )
        if event and event.selection.rows:
            index = event.selection.rows[0]
            number = str(df_display.iloc[index]["Incident"])
            if st.session_state.get("_an_last") != number:
                st.session_state["_an_last"] = number
                st.session_state["selected_incident"] = number
                set_page("Incident Details")
    else:
        st.info("No incidents match the current filters.")

    _section("7 · Evidence-Based Business Insights", "Estimated savings and synthetic baselines are intentionally excluded")
    _business_cards(data["business"])
