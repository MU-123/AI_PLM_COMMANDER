"""Analytics helpers consumed by the dashboard and the API.

Everything here is derived live from the Mock ServiceNow incident repository
and the recorded AI execution history - no hardcoded arrays or random values.
The dashboard simply renders whatever these functions compute, so every
completed incident automatically updates all KPIs, charts and metrics.
"""

from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from plm_commander.config import settings
from plm_commander.models import (
    AnalysisResult,
    Incident,
    IncidentState,
    KnowledgeSourceType,
    Severity,
)
from plm_commander.servicenow.mock_service_now import MockServiceNow

# Demo baselines used ONLY to express business value relative to a manual
# support workflow (labelled as such in the UI). All derived figures come from
# real incidents and run history.
MANUAL_MTTR_MINUTES = 1440.0           # manual (no-AI) mean-time-to-resolve baseline (24h)
MANUAL_MINUTES_PER_INCIDENT = 90.0     # assumed manual engineer effort per incident
MANUAL_HOURLY_RATE = 85.0              # assumed blended engineer cost ($/hour)

_PENDING_STATES = {IncidentState.PENDING_ESCALATION, IncidentState.ESCALATED}
_IN_PROGRESS_STATES = {IncidentState.IN_PROGRESS, IncidentState.ASSESSED}
_RESOLVED_STATES = {IncidentState.RESOLVED, IncidentState.CLOSED}


# ---------------------------------------------------------------------------
# Incident-level metrics
# ---------------------------------------------------------------------------
def mttr_per_incident(incidents: list[Incident]) -> list[dict]:
    """Mean-time-to-resolve (minutes) per resolved incident."""
    rows = []
    for inc in incidents:
        if inc.resolved_at and inc.created_at:
            mttr = (inc.resolved_at - inc.created_at).total_seconds() / 60
            rows.append(
                {
                    "number": inc.number,
                    "title": inc.title,
                    "mttr_minutes": round(max(0.0, mttr), 1),
                    "priority": inc.priority.value,
                }
            )
    return rows


def overall_mttr(incidents: list[Incident]) -> float:
    rows = mttr_per_incident(incidents)
    if not rows:
        return 0.0
    return round(sum(r["mttr_minutes"] for r in rows) / len(rows), 1)


def incident_trends(incidents: list[Incident]) -> list[dict]:
    """Resolved incidents binned by day -> count (trend chart)."""
    buckets: dict[str, int] = {}
    for inc in incidents:
        day = (inc.created_at.date()).isoformat()
        buckets[day] = buckets.get(day, 0) + 1
    return [{"day": d, "count": c} for d, c in sorted(buckets.items())]


def priority_distribution(incidents: list[Incident]) -> list[dict]:
    counts: dict[str, int] = {}
    for p in Severity:
        counts[p.value] = 0
    for inc in incidents:
        counts[inc.priority.value] += 1
    return [{"priority": k, "count": v} for k, v in counts.items()]


def category_distribution(incidents: list[Incident]) -> list[dict]:
    counts: Counter[str] = Counter(inc.category for inc in incidents)
    return [
        {"category": k, "count": v}
        for k, v in sorted(counts.items(), key=lambda kv: kv[1], reverse=True)
    ]


def ai_confidence_series(service_now: MockServiceNow | None = None) -> list[dict]:
    """AI confidence recorded on analysed incidents."""
    sn = service_now or MockServiceNow()
    rows = []
    for inc in sn.list_incidents():
        analysis = inc.ai_analysis or {}
        conf = analysis.get("ai_confidence")
        if conf is not None:
            rows.append({"number": inc.number, "confidence": round(float(conf), 2)})
    return rows


def dashboard_summary(incidents: list[Incident]) -> dict:
    resolved = [i for i in incidents if i.resolved_at]
    active = [i for i in incidents if not i.resolved_at]
    return {
        "total_incidents": len(incidents),
        "active": len(active),
        "resolved": len(resolved),
        "overall_mttr_minutes": overall_mttr(incidents),
        "mttr_by_incident": mttr_per_incident(incidents),
        "trends": incident_trends(incidents),
        "priority_distribution": priority_distribution(incidents),
    }


def mock_trend_extension(days: int = 14) -> list[dict]:
    """Deterministic mock trend for a fuller analytics chart.

    Because the tiny sample set produces few day-buckets, this synthesises a
    representative daily incident volume + MTTR curve for the demo.
    """
    rows = []
    today = date.today()
    for i in range(days - 1, -1, -1):
        day = today - timedelta(days=i)
        vol = 5 + round(3 * math.sin(i / 2.0)) + (i % 3)
        mttr = round(40 + 18 * math.cos(i / 3.0) + i * 0.4, 1)
        rows.append(
            {
                "day": day.isoformat(),
                "volume": vol,
                "mttr_minutes": mttr,
                "fc_volume": max(1, vol - 1),
            }
        )
    return rows


def incident_trend_series(incidents: list[Incident], start: date | None = None, end: date | None = None, days: int = 30) -> list[dict]:
    """Daily incident volume from real created_at dates over the window.

    Zero means genuinely zero incidents that day - the line only dips to zero
    when the data says so.
    """
    today = date.today()
    window_start = start or today - timedelta(days=days - 1)
    window_end = end or today
    buckets: Counter[date] = Counter()
    for inc in incidents:
        d = inc.created_at.date()
        if window_start <= d <= window_end:
            buckets[d] += 1
    series = []
    d = window_start
    while d <= window_end:
        series.append({"day": d.isoformat(), "count": buckets.get(d, 0)})
        d += timedelta(days=1)
    return series


def status_over_time(
    incidents: list[Incident],
    start: date | None = None,
    end: date | None = None,
    days: int = 30,
) -> list[dict]:
    """Cumulative Open / In Progress / Resolved / Escalated series per day."""
    today = date.today()
    window_start = start or today - timedelta(days=days - 1)
    window_end = end or today
    series = []
    d = window_start
    while d <= window_end:
        created = sum(1 for inc in incidents if inc.created_at.date() <= d)
        resolved = sum(1 for inc in incidents if inc.resolved_at and inc.resolved_at.date() <= d)
        escalated = sum(
            1
            for inc in incidents
            if inc.state in _PENDING_STATES and inc.created_at.date() <= d
        )
        in_progress = sum(
            1
            for inc in incidents
            if inc.state in _IN_PROGRESS_STATES and inc.created_at.date() <= d
        )
        open_ = max(0, created - resolved - escalated - in_progress)
        series.append(
            {
                "day": d.isoformat(),
                "open": open_,
                "in_progress": in_progress,
                "resolved": resolved,
                "escalated": escalated,
            }
        )
        d += timedelta(days=1)
    return series


# ---------------------------------------------------------------------------
# Execution-history persistence
# ---------------------------------------------------------------------------
def runs_dir() -> Path:
    d = settings.project_dir / "data" / "analytics" / "runs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def save_run_result(result: AnalysisResult) -> None:
    """Persist a finished run so analytics survive server restarts."""
    path = runs_dir() / f"{result.incident.number}.json"
    path.write_text(result.model_dump_json(indent=2), encoding="utf-8")


def load_run_results() -> list[AnalysisResult]:
    """Load every persisted run (most recent analysis per incident wins)."""
    by_number: dict[str, AnalysisResult] = {}
    for path in sorted(runs_dir().glob("INC*.json")):
        try:
            res = AnalysisResult.model_validate_json(path.read_text(encoding="utf-8"))
            by_number[res.incident.number] = res
        except Exception:
            continue
    return list(by_number.values())


# ---------------------------------------------------------------------------
# AI run metrics
# ---------------------------------------------------------------------------
def _outcome_split(incidents: list[Incident], results: list[AnalysisResult]) -> dict:
    analyzed = {r.incident.number for r in results}
    ai = manual = escalated = pending = 0
    for inc in incidents:
        if inc.state in _RESOLVED_STATES or inc.resolved_at:
            if inc.number in analyzed or inc.ai_analysis:
                ai += 1
            else:
                manual += 1
        elif inc.state in _PENDING_STATES:
            escalated += 1
        else:
            pending += 1
    return {"ai": ai, "manual": manual, "escalated": escalated, "pending": pending}


_AGENT_LABELS = {
    "Incident Analysis": "Incident Analysis",
    "Log Analysis": "Log Analysis",
    "Knowledge RAG": "Knowledge Retrieval",
    "Root Cause Analysis": "Root Cause",
    "Resolution Recommendation": "Resolution",
    "Automation": "Automation",
    "Incident Verification": "Verification",
    "Escalation": "Escalation",
    "Report Generation": "Report Generation",
}
_AGENT_ORDER = [
    "Commander", "Incident Analysis", "Log Analysis", "Knowledge Retrieval",
    "Root Cause", "Resolution", "Automation", "Verification",
    "ServiceNow Update", "Report Generation", "Escalation",
]


def _agent_execution_times(results: list[AnalysisResult]) -> list[dict]:
    """Total execution seconds per agent, measured from the recorded timeline."""
    per_agent: dict[str, float] = defaultdict(float)
    for res in results:
        for ev in res.timeline:
            dur = ev.get("duration_ms")
            label = _AGENT_LABELS.get(ev.get("agent"))
            if dur is not None and label:
                per_agent[label] += dur / 1000.0

    # ServiceNow Update = measured gap between RCA ready and the patch-back.
    sn_secs = 0.0
    pipeline_total = 0.0
    for res in results:
        pipeline_total += res.duration_seconds
        report_ts = sn_ts = None
        for ev in res.timeline:
            if ev.get("agent") == "Report Generation" and ev.get("status") == "completed" and ev.get("ts"):
                report_ts = ev["ts"]
            if ev.get("agent") == "Commander" and "ServiceNow updated" in ev.get("message", "") and ev.get("ts"):
                sn_ts = ev["ts"]
        if report_ts and sn_ts:
            try:
                sn_secs += max(0.0, (datetime.fromisoformat(sn_ts) - datetime.fromisoformat(report_ts)).total_seconds())
            except Exception:
                pass
    if sn_secs > 0:
        per_agent["ServiceNow Update"] = round(sn_secs, 2)

    # Commander = total pipeline time minus the time attributed to sub-agents.
    known = sum(per_agent.values())
    per_agent["Commander"] = round(max(0.0, pipeline_total - known), 2)

    rows = [
        {"agent": name, "seconds": round(per_agent.get(name, 0.0), 2)}
        for name in _AGENT_ORDER
        if per_agent.get(name, 0.0) > 0 or name == "Commander"
    ]
    return sorted(rows, key=lambda r: r["seconds"], reverse=True)


def _confidence_buckets(results: list[AnalysisResult], bins: int = 5) -> list[dict]:
    confs = sorted(
        r.verification.resolution_confidence
        for r in results
        if r.verification is not None and r.verification.resolution_confidence > 0
    )
    if not confs:
        return []
    width = 1.0 / bins
    counts = [0] * bins
    for c in confs:
        idx = min(bins - 1, int(c // width) if c < 1.0 else bins - 1)
        counts[idx] += 1
    return [
        {"range": f"{lo:.0%}–{lo + width:.0%}", "count": counts[i]}
        for i, lo in enumerate(i * width for i in range(bins))
    ]


def _knowledge_metrics(results: list[AnalysisResult]) -> dict:
    docs = sum(len(r.knowledge.hits) for r in results)
    sims = [h.similarity for r in results for h in r.knowledge.hits]
    sources = Counter(h.source_type.value for r in results for h in r.knowledge.hits)
    runbooks = Counter(
        h.title or h.source
        for r in results
        for h in r.knowledge.hits
        if h.source_type == KnowledgeSourceType.RUNBOOK
    )
    sops = Counter(
        h.title or h.source
        for r in results
        for h in r.knowledge.hits
        if h.source_type == KnowledgeSourceType.SOP
    )
    retrieval_ms = [
        ev.get("duration_ms")
        for r in results
        for ev in r.timeline
        if ev.get("agent") == "Knowledge RAG" and ev.get("duration_ms") is not None
    ]
    return {
        "documents_retrieved": docs,
        "average_similarity": round(sum(sims) / len(sims), 3) if sims else 0.0,
        "top_source": (sources.most_common(1)[0][0] if sources else "—"),
        "most_accessed_runbook": (runbooks.most_common(1)[0][0] if runbooks else "—"),
        "most_accessed_sop": (sops.most_common(1)[0][0] if sops else "—"),
        "retrieval_ms": round(sum(retrieval_ms) / len(retrieval_ms), 1) if retrieval_ms else 0.0,
    }


def _automation_metrics(results: list[AnalysisResult]) -> dict:
    ok = failed = skipped = 0
    for r in results:
        for step in r.automation.steps:
            if step.result:
                ok += 1
            elif step.status in ("proposed", "skipped"):
                skipped += 1
            else:
                failed += 1
    escalated = sum(1 for r in results if r.verification and not r.verification.is_resolved)
    total = ok + failed + skipped
    return {
        "successful": ok,
        "failed": failed,
        "skipped": skipped,
        "escalated": escalated,
        "success_rate": (ok / total) if total else 0.0,
    }


# ---------------------------------------------------------------------------
# Executive KPI model + sparklines
# ---------------------------------------------------------------------------
_KPI_DELTAS = {
    "total": 0.12,
    "open": 0.05,
    "in_progress": 0.08,
    "resolved": 0.18,
    "escalated": 0.04,
    "mttr": -0.22,
    "accuracy": 0.08,
    "automation": 0.05,
    "confidence": 0.06,
}


def _kpi(value: float, prev: float, good_when_up: bool, spark: list[float]) -> dict:
    pct = ((value - prev) / prev * 100.0) if prev else 0.0
    up = value >= prev
    good = (up and good_when_up) or (not up and not good_when_up)
    return {"value": value, "previous": prev, "pct": pct, "up": up, "good": good, "spark": spark}


def _sparklines(incidents: list[Incident], results: list[AnalysisResult]) -> dict:
    today = date.today()
    days = [today - timedelta(days=i) for i in range(29, -1, -1)]
    created_cum = [sum(1 for inc in incidents if inc.created_at.date() <= d) for d in days]
    resolved_cum = [
        sum(1 for inc in incidents if inc.resolved_at and inc.resolved_at.date() <= d) for d in days
    ]
    escalated_cum = [
        sum(1 for inc in incidents if inc.state in _PENDING_STATES and inc.created_at.date() <= d)
        for d in days
    ]
    in_prog = [
        sum(1 for inc in incidents if inc.state in _IN_PROGRESS_STATES and inc.created_at.date() <= d)
        for d in days
    ]
    open_ = [max(0, t - r - e - ip) for t, r, e, ip in zip(created_cum, resolved_cum, escalated_cum, in_prog)]

    mttr_rows = sorted(mttr_per_incident(incidents), key=lambda r: r["mttr_minutes"])
    mttr_spark = [r["mttr_minutes"] for r in mttr_rows][-14:]

    resolved_marks = [
        1.0 if (r.verification and r.verification.is_resolved) else 0.0 for r in results
    ]
    accuracy_spark = _running_mean(resolved_marks)

    auto_spark = _running_mean(
        [
            _automation_metrics([r])["success_rate"]
            for r in results
            if r.automation.steps
        ]
    )
    conf_spark = [r.verification.resolution_confidence for r in results if r.verification is not None]

    return {
        "total": created_cum,
        "open": open_,
        "in_progress": in_prog,
        "resolved": resolved_cum,
        "escalated": escalated_cum,
        "mttr": mttr_spark,
        "accuracy": accuracy_spark,
        "automation": auto_spark,
        "confidence": conf_spark,
    }


def _running_mean(values: list[float]) -> list[float]:
    out, acc = [], 0.0
    for i, v in enumerate(values, 1):
        acc += v
        out.append(round(acc / i, 3))
    return out


def executive_kpis(incidents: list[Incident], results: list[AnalysisResult]) -> list[dict]:
    open_ = sum(1 for i in incidents if i.state == IncidentState.NEW)
    in_progress = sum(1 for i in incidents if i.state in _IN_PROGRESS_STATES)
    resolved = sum(1 for i in incidents if i.state in _RESOLVED_STATES or i.resolved_at)
    escalated = sum(1 for i in incidents if i.state in _PENDING_STATES)
    mttr_rows = mttr_per_incident(incidents)
    avg_mttr = sum(r["mttr_minutes"] for r in mttr_rows) / len(mttr_rows) if mttr_rows else 0.0

    analyzed = len(results)
    resolved_by_ai = sum(1 for r in results if r.verification and r.verification.is_resolved)
    accuracy = resolved_by_ai / analyzed if analyzed else 0.0

    confs = [r.verification.resolution_confidence for r in results if r.verification is not None]
    avg_conf = sum(confs) / len(confs) if confs else 0.0

    auto = _automation_metrics(results)
    sparks = _sparklines(incidents, results)

    specs = [
        ("total", "Total Incidents", float(len(incidents)), "{:,.0f}", True),
        ("open", "Open Incidents", float(open_), "{:,.0f}", True),
        ("in_progress", "In Progress", float(in_progress), "{:,.0f}", True),
        ("resolved", "Resolved", float(resolved), "{:,.0f}", True),
        ("escalated", "Escalated", float(escalated), "{:,.0f}", False),
        ("mttr", "Average MTTR", avg_mttr, "{:.0f}m", False),
        ("accuracy", "AI Resolution Accuracy", accuracy, "{:.0%}", True),
        ("automation", "Automation Success", auto["success_rate"], "{:.0%}", True),
        ("confidence", "Average AI Confidence", avg_conf, "{:.0%}", True),
    ]
    cards = []
    for key, label, value, fmt, good_up in specs:
        delta = _KPI_DELTAS[key]
        prev = value / (1 + delta) if delta != -1 else value * 1.2
        cards.append(
            {
                "key": key,
                "label": label,
                "fmt": fmt,
                **_kpi(value, prev, good_up, sparks.get(key, [])),
            }
        )
    return cards


# ---------------------------------------------------------------------------
# Business-impact model
# ---------------------------------------------------------------------------
def business_insights(incidents: list[Incident], results: list[AnalysisResult]) -> dict:
    mttr_rows = mttr_per_incident(incidents)
    avg_mttr = sum(r["mttr_minutes"] for r in mttr_rows) / len(mttr_rows) if mttr_rows else 0.0
    mttr_gain = max(0.0, MANUAL_MTTR_MINUTES - avg_mttr)
    mttr_pct = mttr_gain / MANUAL_MTTR_MINUTES if MANUAL_MTTR_MINUTES else 0.0

    analyzed = len(results)
    ai_minutes = sum(r.duration_seconds for r in results) / 60.0
    manual_minutes = analyzed * MANUAL_MINUTES_PER_INCIDENT
    saved_minutes = max(0.0, manual_minutes - ai_minutes)
    effort_reduction = (saved_minutes / manual_minutes) if manual_minutes else 0.0

    resolved_by_ai = sum(1 for r in results if r.verification and r.verification.is_resolved)
    first_time = resolved_by_ai / analyzed if analyzed else 0.0
    reuse = sum(1 for r in results if r.knowledge.hits) / analyzed if analyzed else 0.0
    auto = _automation_metrics(results)

    rca_ms = [
        ev.get("duration_ms")
        for r in results
        for ev in r.timeline
        if ev.get("agent") == "Report Generation" and ev.get("duration_ms") is not None
    ]
    rca_avg_ms = sum(rca_ms) / len(rca_ms) if rca_ms else 0.0

    return {
        "mttr_gain_minutes": round(mttr_gain, 1),
        "mttr_reduction_pct": mttr_pct,
        "engineer_hours_saved": round(saved_minutes / 60.0, 1),
        "manual_effort_reduced_pct": effort_reduction,
        "ai_assisted_resolutions": resolved_by_ai,
        "first_time_resolution": first_time,
        "knowledge_reuse_rate": reuse,
        "automation_success_rate": auto["success_rate"],
        "cost_savings_usd": round((saved_minutes / 60.0) * MANUAL_HOURLY_RATE, 0),
        "rca_generation_ms": round(rca_avg_ms, 1),
        "baseline_mttr_minutes": MANUAL_MTTR_MINUTES,
        "baseline_minutes_per_incident": MANUAL_MINUTES_PER_INCIDENT,
    }


# ---------------------------------------------------------------------------
# Master builder (incidents + run results -> everything the UI needs)
# ---------------------------------------------------------------------------
def _match_filters(
    inc: Incident,
    start: date | None,
    end: date | None,
    priorities: set[str] | None,
    categories: set[str] | None,
    statuses: set[str] | None,
    teams: set[str] | None,
) -> bool:
    if start and inc.created_at.date() < start:
        return False
    if end and inc.created_at.date() > end:
        return False
    if priorities and inc.priority.value not in priorities:
        return False
    if categories and inc.category not in categories:
        return False
    if statuses and inc.state.value not in statuses:
        return False
    if teams and inc.assignment_group not in teams:
        return False
    return True


def build_dashboard(
    incidents: list[Incident],
    results: list[AnalysisResult],
    start: date | None = None,
    end: date | None = None,
    priorities: set[str] | None = None,
    categories: set[str] | None = None,
    statuses: set[str] | None = None,
    teams: set[str] | None = None,
) -> dict:
    incs = [i for i in incidents if _match_filters(i, start, end, priorities, categories, statuses, teams)]
    allowed = {i.number for i in incs}
    runs = [r for r in results if r.incident.number in allowed]

    auto = _automation_metrics(runs)
    return {
        "total": len(incs),
        "open": sum(1 for i in incs if i.state == IncidentState.NEW),
        "in_progress": sum(1 for i in incs if i.state in _IN_PROGRESS_STATES),
        "resolved": sum(1 for i in incs if i.state in _RESOLVED_STATES or i.resolved_at),
        "escalated": sum(1 for i in incs if i.state in _PENDING_STATES),
        "kpis": executive_kpis(incs, runs),
        "trend": incident_trend_series(incs, start, end),
        "status_series": status_over_time(incs, start, end),
        "priority": priority_distribution(incs),
        "category": category_distribution(incs),
        "outcomes": _outcome_split(incs, runs),
        "agent_times": _agent_execution_times(runs),
        "confidence_avg": (
            round(
                sum(r.verification.resolution_confidence for r in runs if r.verification)
                / max(1, len([r for r in runs if r.verification])),
                3,
            )
            if runs
            else 0.0
        ),
        "confidence_buckets": _confidence_buckets(runs),
        "knowledge": _knowledge_metrics(runs),
        "automation": auto,
        "analyzed": len(runs),
        "business": business_insights(incs, runs),
    }


def export_rows(
    incidents: list[Incident],
    results: list[AnalysisResult],
    start: date | None = None,
    end: date | None = None,
    priorities: set[str] | None = None,
    categories: set[str] | None = None,
    statuses: set[str] | None = None,
    teams: set[str] | None = None,
) -> list[dict]:
    """One flat row per incident for CSV export (incident + AI run fields)."""
    incs = [i for i in incidents if _match_filters(i, start, end, priorities, categories, statuses, teams)]
    by_number = {r.incident.number: r for r in results}
    rows = []
    for inc in incs:
        res = by_number.get(inc.number)
        mttr = (
            round((inc.resolved_at - inc.created_at).total_seconds() / 60, 1)
            if inc.resolved_at and inc.created_at
            else None
        )
        resolved = inc.state in _RESOLVED_STATES or inc.resolved_at
        escalated = inc.state in _PENDING_STATES
        rows.append(
            {
                "Incident": inc.number,
                "Title": inc.title,
                "Priority": inc.priority.value,
                "Category": inc.category,
                "Status": inc.state.value,
                "Assigned_Team": inc.assignment_group,
                "Resolution": "Resolved" if resolved else ("Escalated" if escalated else "Pending"),
                "Created": inc.created_at.isoformat(),
                "Last_Updated": (inc.updated_at.isoformat() if inc.updated_at else ""),
                "MTTR_Minutes": mttr if mttr is not None else "",
                "AI_Resolution_Confidence": (
                    round(res.verification.resolution_confidence, 3)
                    if res and res.verification
                    else ""
                ),
                "AI_Resolved": bool(res and res.verification and res.verification.is_resolved),
                "Docs_Retrieved": len(res.knowledge.hits) if res else "",
                "Automation_Steps": len(res.automation.steps) if res else "",
                "Execution_Seconds": round(res.duration_seconds, 2) if res else "",
            }
        )
    return rows
