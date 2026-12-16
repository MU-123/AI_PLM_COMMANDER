"""Analytics helpers consumed by the dashboard and the API.

Everything here is derived live from the Mock ServiceNow incident repository
and the recorded AI execution history - no hardcoded arrays or random values.
The dashboard simply renders whatever these functions compute, so every
completed incident automatically updates all KPIs, charts and metrics.
"""

from __future__ import annotations

import json
import hashlib
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from loguru import logger

from plm_commander.config import settings
from plm_commander.models import (
    AnalysisResult,
    Incident,
    IncidentState,
    KnowledgeSourceType,
    Severity,
)
from plm_commander.servicenow.mock_service_now import MockServiceNow
from plm_commander.services.synthetic_data import SyntheticDataStore

_PENDING_STATES = {IncidentState.PENDING_ESCALATION, IncidentState.ESCALATED}
_IN_PROGRESS_STATES = {IncidentState.IN_PROGRESS, IncidentState.ASSESSED}
_RESOLVED_STATES = {IncidentState.RESOLVED, IncidentState.CLOSED}


def _utc_datetime(value: datetime) -> datetime:
    """Treat naive persisted timestamps as UTC and normalize aware values."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _utc_date(value: datetime) -> date:
    return _utc_datetime(value).date()


def _status_key(incident: Incident) -> str:
    if incident.state in _RESOLVED_STATES or incident.resolved_at:
        return "resolved"
    if incident.state in _PENDING_STATES:
        return "escalated"
    if incident.state in _IN_PROGRESS_STATES:
        return "in_progress"
    return "open"


def _enum_value(value: object) -> str:
    return str(getattr(value, "value", value))


def _run_timestamp(result: AnalysisResult) -> datetime:
    timestamps = []
    for event in result.timeline:
        ts = event.get("ts")
        if not ts:
            continue
        try:
            timestamps.append(_utc_datetime(datetime.fromisoformat(str(ts))))
        except ValueError:
            continue
    return max(timestamps, default=_utc_datetime(result.incident.updated_at))


def analysis_run_key(result: AnalysisResult) -> str:
    """Return a stable content key for an execution record."""
    payload = json.dumps(
        result.model_dump(mode="json"),
        sort_keys=True,
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _run_origin(result: AnalysisResult) -> str:
    timestamps = []
    for record in result.execution_history:
        timestamps.append(_utc_datetime(record.timestamp))
    for event in result.timeline:
        ts = event.get("ts")
        if not ts:
            continue
        try:
            timestamps.append(_utc_datetime(datetime.fromisoformat(str(ts))))
        except ValueError:
            continue
    origin = min(timestamps) if timestamps else _utc_datetime(result.incident.created_at)
    return f"{result.incident.number}:{origin.isoformat()}"


def _dedupe_runs(results: list[AnalysisResult]) -> list[AnalysisResult]:
    """Keep the latest snapshot per execution while preserving distinct runs."""
    unique: dict[str, AnalysisResult] = {}
    for result in sorted(results, key=_run_timestamp):
        unique[_run_origin(result)] = result
    return list(unique.values())


def _latest_runs(results: list[AnalysisResult]) -> list[AnalysisResult]:
    """Return only the most recent analysis for each incident."""
    latest: dict[str, AnalysisResult] = {}
    for result in _dedupe_runs(results):
        number = result.incident.number
        current = latest.get(number)
        if current is None or _run_timestamp(result) >= _run_timestamp(current):
            latest[number] = result
    return list(latest.values())


# ---------------------------------------------------------------------------
# Incident-level metrics
# ---------------------------------------------------------------------------
def mttr_per_incident(incidents: list[Incident]) -> list[dict]:
    """Mean-time-to-resolve (minutes) per resolved incident."""
    rows = []
    for inc in incidents:
        if inc.resolved_at and inc.created_at:
            mttr = (
                _utc_datetime(inc.resolved_at) - _utc_datetime(inc.created_at)
            ).total_seconds() / 60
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
    """Incidents created per day."""
    buckets: dict[str, int] = {}
    for inc in incidents:
        day = _utc_date(inc.created_at).isoformat()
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
        d = _utc_date(inc.created_at)
        if window_start <= d <= window_end:
            buckets[d] += 1
    series = []
    d = window_start
    while d <= window_end:
        series.append({"day": d.isoformat(), "count": buckets.get(d, 0)})
        d += timedelta(days=1)
    return series


def mock_trend_extension(
    days: int = 14, incidents: list[Incident] | None = None
) -> list[dict]:
    """Compatibility response for the dashboard API, derived from incidents."""
    source = incidents if incidents is not None else MockServiceNow().list_incidents()
    if not source:
        return []
    today = date.today()
    start = today - timedelta(days=max(1, days) - 1)
    daily = {row["day"]: row["count"] for row in incident_trend_series(source, start, today)}
    by_number = {incident.number: incident for incident in source}
    resolved_by_day: dict[str, list[float]] = defaultdict(list)
    for row in mttr_per_incident(source):
        incident = by_number.get(row["number"])
        if incident and incident.resolved_at:
            resolved_by_day[_utc_date(incident.resolved_at).isoformat()].append(
                row["mttr_minutes"]
            )
    rows = []
    for index in range(max(1, days)):
        day = (start + timedelta(days=index)).isoformat()
        durations = resolved_by_day.get(day, [])
        rows.append(
            {
                "day": day,
                "volume": daily.get(day, 0),
                "mttr_minutes": (
                    round(sum(durations) / len(durations), 1) if durations else None
                ),
                "fc_volume": None,
            }
        )
    return rows


def status_over_time(
    incidents: list[Incident],
    start: date | None = None,
    end: date | None = None,
    days: int = 30,
) -> list[dict]:
    """Current status of incidents grouped by their creation date."""
    if not incidents:
        return []
    today = date.today()
    window_start = start or today - timedelta(days=days - 1)
    window_end = end or today
    buckets: dict[date, Counter[str]] = defaultdict(Counter)
    for inc in incidents:
        created = _utc_date(inc.created_at)
        if not window_start <= created <= window_end:
            continue
        buckets[created][_status_key(inc)] += 1

    series = []
    current = window_start
    while current <= window_end:
        counts = buckets[current]
        series.append(
            {
                "day": current.isoformat(),
                "open": counts["open"],
                "in_progress": counts["in_progress"],
                "resolved": counts["resolved"],
                "escalated": counts["escalated"],
            }
        )
        current += timedelta(days=1)
    return series


# ---------------------------------------------------------------------------
# Execution-history persistence
# ---------------------------------------------------------------------------
def runs_dir() -> Path:
    d = settings.project_dir / "data" / "analytics" / "runs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def save_run_result(result: AnalysisResult) -> None:
    """Persist the latest result and retain every distinct run snapshot."""
    path = runs_dir() / f"{result.incident.number}.json"
    history_dir = runs_dir() / "history"
    history_dir.mkdir(parents=True, exist_ok=True)
    if path.exists():
        previous = path.read_text(encoding="utf-8")
        previous_result = AnalysisResult.model_validate_json(previous)
        if _run_origin(previous_result) != _run_origin(result):
            previous_key = analysis_run_key(previous_result)
            previous_path = history_dir / f"{result.incident.number}_{previous_key}.json"
            if not previous_path.exists():
                previous_path.write_text(previous, encoding="utf-8")
    payload = result.model_dump_json(indent=2)
    current_path = history_dir / f"{result.incident.number}_{analysis_run_key(result)}.json"
    if not current_path.exists():
        current_path.write_text(payload, encoding="utf-8")
    path.write_text(payload, encoding="utf-8")


def load_run_results() -> list[AnalysisResult]:
    """Load persisted run history, de-duplicating canonical and archive copies."""
    results: list[AnalysisResult] = []
    directory = runs_dir()
    paths = sorted(directory.glob("INC*.json"))
    paths.extend(sorted((directory / "history").glob("INC*.json")))
    for path in paths:
        try:
            res = AnalysisResult.model_validate_json(path.read_text(encoding="utf-8"))
            results.append(res)
        except (OSError, ValueError) as exc:
            logger.warning("Could not load analytics run {}: {}", path, exc)
    return _dedupe_runs(results)


def _incident_verified_resolution(incident: Incident) -> bool | None:
    verification = _incident_analysis(incident).get("verification")
    if isinstance(verification, dict) and isinstance(
        verification.get("is_resolved"), bool
    ):
        return verification["is_resolved"]
    return None


def _incident_resolution_confidence(incident: Incident) -> float | None:
    verification = _incident_analysis(incident).get("verification")
    if not isinstance(verification, dict):
        return None
    confidence = verification.get("resolution_confidence")
    if confidence is None:
        return None
    try:
        value = float(confidence)
    except (TypeError, ValueError):
        return None
    return value if 0.0 <= value <= 1.0 else None


def _verified_resolution(result: AnalysisResult) -> bool | None:
    if result.verification is not None:
        return result.verification.is_resolved
    return _incident_verified_resolution(result.incident)


def _run_outcome(result: AnalysisResult) -> str:
    state = _enum_value(result.agent_state).lower()
    event_statuses = {
        _enum_value(record.status).lower() for record in result.execution_history
    }
    if state == "failed" or "failed" in event_statuses:
        return "failed"
    verified = _verified_resolution(result)
    if verified is True:
        return "verified_resolved"
    if verified is False or state == "escalated":
        return "escalated"
    if state in {"awaiting_approval", "awaiting_engineer_approval"}:
        return "awaiting_approval"
    if state == "completed":
        return "completed_unverified"
    if result.root_cause or result.report or result.timeline or result.execution_history:
        return "completed_unverified"
    return "unknown"


def _outcome_split(incidents: list[Incident], results: list[AnalysisResult]) -> dict:
    results = _latest_runs(results)
    by_number = {r.incident.number: r for r in results}
    ai = manual = escalated = pending = 0
    for inc in incidents:
        outcome = _run_outcome(by_number[inc.number]) if inc.number in by_number else None
        verified = (
            _verified_resolution(by_number[inc.number])
            if inc.number in by_number
            else _incident_verified_resolution(inc)
        )
        if inc.state in _RESOLVED_STATES or inc.resolved_at:
            if outcome == "verified_resolved" or verified is True:
                ai += 1
            else:
                manual += 1
        elif inc.state in _PENDING_STATES or outcome == "escalated":
            escalated += 1
        else:
            pending += 1
    return {"ai": ai, "manual": manual, "escalated": escalated, "pending": pending}


def _run_metrics(
    results: list[AnalysisResult], incidents: list[Incident] | None = None
) -> dict:
    results = _dedupe_runs(results)
    outcomes = [_run_outcome(result) for result in results]
    verified = [
        outcome
        for outcome in outcomes
        if outcome in {"verified_resolved", "escalated"}
    ]
    represented = {result.incident.number for result in results}
    for incident in incidents or []:
        if incident.number in represented:
            continue
        outcome = _incident_verified_resolution(incident)
        if outcome is not None:
            verified.append("verified_resolved" if outcome else "escalated")
    resolved_count = verified.count("verified_resolved")
    execution_times = [r.duration_seconds for r in results if r.duration_seconds > 0]
    return {
        "total": len(results),
        "successful": sum(outcome != "failed" for outcome in outcomes),
        "failed": outcomes.count("failed"),
        "escalated": outcomes.count("escalated"),
        "awaiting_approval": outcomes.count("awaiting_approval"),
        "unverified": sum(
            outcome in {"completed_unverified", "awaiting_approval", "unknown"}
            for outcome in outcomes
        ),
        "verified_resolved": resolved_count,
        "verified_outcomes": len(verified),
        "resolution_accuracy": resolved_count / len(verified) if verified else 0.0,
        "average_execution_seconds": (
            sum(execution_times) / len(execution_times) if execution_times else 0.0
        ),
    }


def _agent_effectiveness(results: list[AnalysisResult]) -> list[dict]:
    totals: dict[str, Counter[str]] = defaultdict(Counter)
    for result in _dedupe_runs(results):
        for record in result.execution_history:
            status = _enum_value(record.status).lower()
            if status in {"completed", "failed"}:
                totals[record.agent][status] += 1
                totals[record.agent]["attempts"] += max(1, record.attempts)
    rows = []
    for agent, counts in sorted(totals.items()):
        attempts = counts["completed"] + counts["failed"]
        completed = counts["completed"]
        rows.append(
            {
                "agent": agent,
                "attempts": attempts,
                "invocation_attempts": counts["attempts"],
                "completed": completed,
                "failed": counts["failed"],
                "success_rate": completed / attempts if attempts else 0.0,
            }
        )
    return rows


def _mcp_signature(row: dict) -> tuple[str, str, str, bool]:
    arguments = row.get("arguments", {})
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except ValueError:
            pass
    return (
        str(row.get("server", "")),
        str(row.get("tool", "")),
        json.dumps(arguments, sort_keys=True, default=str),
        bool(row.get("success", False)),
    )


def _mcp_incident_number(row: dict) -> str | None:
    args = row.get("arguments", {})
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return None
    if not isinstance(args, dict):
        return None
    if isinstance(args.get("incident"), dict):
        return str(args["incident"].get("number") or "") or None
    number = args.get("incident_number") or args.get("number")
    return str(number) if number else None


def _mcp_metrics(
    results: list[AnalysisResult],
    incidents: list[Incident],
    records: list[dict] | None = None,
    start: date | None = None,
    end: date | None = None,
    include_unscoped: bool = True,
) -> dict:
    """Combine durable MCP logs with run snapshots without double-counting."""
    allowed = {incident.number for incident in incidents}
    run_rows = []
    for result in _dedupe_runs(results):
        for invocation in result.mcp_history:
            run_rows.append(invocation.model_dump(mode="json"))

    persisted = []
    for row in records or []:
        number = _mcp_incident_number(row)
        if number and number not in allowed:
            continue
        if number is None and not include_unscoped:
            continue
        timestamp = row.get("timestamp")
        if timestamp:
            try:
                event_day = _utc_date(datetime.fromisoformat(str(timestamp)))
            except ValueError:
                event_day = None
            if event_day and ((start and event_day < start) or (end and event_day > end)):
                continue
        persisted.append(row)

    persisted_counts = Counter(_mcp_signature(row) for row in persisted)
    snapshot_counts: Counter[tuple[str, str, str, bool]] = Counter()
    combined = list(persisted)
    for row in run_rows:
        number = _mcp_incident_number(row)
        if number and number not in allowed:
            continue
        signature = _mcp_signature(row)
        snapshot_counts[signature] += 1
        if snapshot_counts[signature] > persisted_counts[signature]:
            combined.append(row)

    tools: Counter[str] = Counter()
    successes = failures = 0
    durations = []
    for row in combined:
        tools[f"{row.get('server', '')}/{row.get('tool', '')}"] += 1
        if row.get("success"):
            successes += 1
        else:
            failures += 1
        duration = row.get("duration_ms")
        if duration is not None:
            durations.append(float(duration))
    combined.sort(key=lambda row: str(row.get("timestamp", "")), reverse=True)
    return {
        "total": successes + failures,
        "successful": successes,
        "failed": failures,
        "success_rate": successes / (successes + failures) if successes + failures else 0.0,
        "average_duration_ms": sum(durations) / len(durations) if durations else 0.0,
        "tools": [{"tool": name, "count": count} for name, count in tools.most_common()],
        "history": combined[:100],
    }


def _incident_analysis(incident: Incident) -> dict:
    return incident.ai_analysis if isinstance(incident.ai_analysis, dict) else {}


def _root_cause_value(incident: Incident, result: AnalysisResult | None) -> str:
    if result and result.root_cause and result.root_cause.cause.strip():
        return result.root_cause.cause.strip()
    value = _incident_analysis(incident).get("root_cause")
    if isinstance(value, dict):
        value = value.get("cause")
    return str(value).strip() if value else ""


def _log_errors(incidents: list[Incident], results: list[AnalysisResult]) -> list[dict]:
    by_number = {result.incident.number: result for result in results}
    counts: Counter[str] = Counter()
    error_pattern = re.compile(r"\b(?:ERROR|FATAL|CRITICAL)\b", re.IGNORECASE)
    message_pattern = re.compile(r'\bmsg="([^"]*)"')
    for incident in incidents:
        result = by_number.get(incident.number)
        evidence = result.log_analysis.evidence if result else []
        found = {item.message.strip() for item in evidence if item.message.strip()}
        log_file = incident.log_file
        path = settings.project_dir / "data" / "logs" / log_file if log_file else None
        if path and path.is_file():
            try:
                for line in path.read_text(encoding="utf-8").splitlines():
                    if error_pattern.search(line):
                        match = message_pattern.search(line)
                        found.add(match.group(1).strip() if match else line.strip())
            except OSError as exc:
                logger.warning("Could not read log {} for analytics: {}", path, exc)
        counts.update(message for message in found if message)
    return [{"error": error, "count": count} for error, count in counts.most_common()]


def _root_cause_analytics(
    incidents: list[Incident], results: list[AnalysisResult]
) -> dict:
    by_number = {result.incident.number: result for result in _latest_runs(results)}
    root_causes: Counter[str] = Counter()
    modules: Counter[str] = Counter()
    recommendations: Counter[str] = Counter()
    remediation_success = remediation_failed = remediation_unverified = 0
    escalations = []
    root_cause_incidents: dict[str, list[str]] = defaultdict(list)

    for incident in incidents:
        result = by_number.get(incident.number)
        cause = _root_cause_value(incident, result)
        if cause:
            root_causes[cause] += 1
            root_cause_incidents[cause].append(incident.number)
        payload = _incident_analysis(incident)
        analysis = result.incident_analysis if result else {}
        incident_modules = set()
        module = analysis.get("primary_module") or payload.get("primary_module")
        if module:
            incident_modules.add(str(module))
        for value in (analysis.get("affected_applications") or payload.get("affected_applications") or []):
            incident_modules.add(str(value))
        modules.update(incident_modules)

        values = []
        if result:
            values = [item.action for item in result.resolution.recommendations]
        if not values:
            values = [
                item.get("action", "") if isinstance(item, dict) else str(item)
                for item in payload.get("recommendations", [])
            ]
        recommendations.update(value.strip() for value in values if value.strip())

        verified = (
            _verified_resolution(result)
            if result
            else _incident_verified_resolution(incident)
        )
        remediation = incident.remediation
        if remediation and remediation.status.lower() == "failed":
            remediation_failed += 1
        elif verified is True:
            remediation_success += 1
        elif verified is False:
            remediation_failed += 1
        elif remediation:
            remediation_unverified += 1

        escalated = incident.state in _PENDING_STATES or bool(
            incident.escalation_team or incident.escalation_reason
        )
        if escalated:
            escalations.append(
                {
                    "incident": incident.number,
                    "team": incident.escalation_team or "Unassigned",
                    "reason": incident.escalation_reason or "Not recorded",
                    "status": incident.state.value,
                }
            )

    return {
        "root_causes": [
            {"root_cause": cause, "count": count}
            for cause, count in root_causes.most_common()
        ],
        "modules": [
            {"module": module, "count": count}
            for module, count in modules.most_common()
        ],
        "errors": _log_errors(incidents, results),
        "recommendations": [
            {"resolution": resolution, "count": count}
            for resolution, count in recommendations.most_common()
        ],
        "remediation": {
            "successful": remediation_success,
            "failed": remediation_failed,
            "unverified": remediation_unverified,
        },
        "escalations": escalations,
        "repeat_incidents": [
            {
                "root_cause": cause,
                "incidents": numbers,
                "count": len(numbers),
            }
            for cause, numbers in root_cause_incidents.items()
            if len(numbers) > 1
        ],
    }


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
    results = _dedupe_runs(results)
    if not results:
        return []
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


def _confidence_buckets(
    results: list[AnalysisResult],
    bins: int = 5,
    incidents: list[Incident] | None = None,
) -> list[dict]:
    confs = [
        r.verification.resolution_confidence
        for r in results
        if r.verification is not None
    ]
    represented = {result.incident.number for result in results}
    confs.extend(
        confidence
        for incident in incidents or []
        if incident.number not in represented
        if (confidence := _incident_resolution_confidence(incident)) is not None
    )
    confs.sort()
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
    results = _dedupe_runs(results)
    ok = failed = skipped = 0
    for r in results:
        for step in r.automation.steps:
            if step.result:
                ok += 1
            elif step.status.lower() in ("proposed", "skipped"):
                skipped += 1
            else:
                failed += 1
    escalated = sum(1 for r in results if _run_outcome(r) == "escalated")
    attempted = ok + failed
    return {
        "successful": ok,
        "failed": failed,
        "skipped": skipped,
        "escalated": escalated,
        "attempted": attempted,
        "success_rate": ok / attempted if attempted else 0.0,
    }


# ---------------------------------------------------------------------------
# Executive KPI model + sparklines
# ---------------------------------------------------------------------------
def _kpi(
    value: float,
    previous: float | None,
    good_when_up: bool,
    spark: list[float],
    available: bool = True,
    previous_available: bool = True,
) -> dict:
    if not available:
        return {
            "value": value,
            "previous": previous,
            "pct": None,
            "change": None,
            "up": None,
            "good": None,
            "available": False,
            "spark": spark,
        }
    if previous is None or not previous_available:
        return {
            "value": value,
            "previous": None,
            "pct": None,
            "change": None,
            "up": None,
            "good": None,
            "available": True,
            "spark": spark,
        }
    change = value - previous
    up = change >= 0
    pct = change / previous * 100.0 if previous != 0 else None
    good = (up and good_when_up) or (not up and not good_when_up)
    return {
        "value": value,
        "previous": previous,
        "pct": pct,
        "change": change,
        "up": up,
        "good": good,
        "available": True,
        "spark": spark,
    }


def _kpi_values(incidents: list[Incident], results: list[AnalysisResult]) -> dict:
    runs = _run_metrics(results, incidents)
    statuses = Counter(_status_key(incident) for incident in incidents)
    mttr_rows = mttr_per_incident(incidents)
    avg_mttr = (
        sum(r["mttr_minutes"] for r in mttr_rows) / len(mttr_rows)
        if mttr_rows
        else 0.0
    )
    automation = _automation_metrics(results)
    confidences = [
        r.verification.resolution_confidence
        for r in _dedupe_runs(results)
        if r.verification is not None
    ]
    represented = {result.incident.number for result in results}
    confidences.extend(
        confidence
        for incident in incidents
        if incident.number not in represented
        if (confidence := _incident_resolution_confidence(incident)) is not None
    )
    verified_count = runs["verified_outcomes"]
    return {
        "total": float(len(incidents)),
        "open": float(statuses["open"]),
        "in_progress": float(statuses["in_progress"]),
        "resolved": float(statuses["resolved"]),
        "escalated": float(statuses["escalated"]),
        "mttr": avg_mttr,
        "accuracy": runs["resolution_accuracy"],
        "automation": automation["success_rate"],
        "confidence": sum(confidences) / len(confidences) if confidences else 0.0,
        "availability": {
            "total": True,
            "open": True,
            "in_progress": True,
            "resolved": True,
            "escalated": True,
            "mttr": bool(mttr_rows),
            "accuracy": bool(verified_count),
            "automation": bool(automation["attempted"]),
            "confidence": bool(confidences),
        },
    }


def executive_kpis(
    incidents: list[Incident],
    results: list[AnalysisResult],
    previous_incidents: list[Incident] | None = None,
    previous_results: list[AnalysisResult] | None = None,
) -> list[dict]:
    values = _kpi_values(incidents, results)
    previous_values = (
        _kpi_values(previous_incidents, previous_results or [])
        if previous_incidents is not None
        else None
    )
    spark = [
        float(count)
        for _, count in sorted(
            Counter(_utc_date(incident.created_at) for incident in incidents).items()
        )
    ][-30:]
    auto = _automation_metrics(results)
    specs = [
        ("total", "Total Incidents", "{:,.0f}", True),
        ("open", "Open Incidents", "{:,.0f}", False),
        ("in_progress", "In Progress", "{:,.0f}", False),
        ("resolved", "Resolved", "{:,.0f}", True),
        ("escalated", "Escalated", "{:,.0f}", False),
        ("mttr", "Average MTTR", "{:.0f}m", False),
        ("accuracy", "AI Resolution Accuracy", "{:.0%}", True),
        ("automation", "Automation Success", "{:.0%}", True),
        ("confidence", "Average AI Confidence", "{:.0%}", True),
    ]
    cards = []
    for key, label, fmt, good_up in specs:
        previous = previous_values[key] if previous_values else None
        previous_available = (
            previous_values["availability"][key] if previous_values else False
        )
        cards.append(
            {
                "key": key,
                "label": label,
                "fmt": fmt,
                **_kpi(
                    values[key],
                    previous,
                    good_up,
                    spark,
                    available=values["availability"][key],
                    previous_available=previous_available,
                ),
            }
        )
    return cards


def business_insights(incidents: list[Incident], results: list[AnalysisResult]) -> dict:
    results = _dedupe_runs(results)
    run_metrics = _run_metrics(results, incidents)
    reuse = sum(1 for r in results if r.knowledge.hits) / len(results) if results else 0.0
    auto = _automation_metrics(results)
    return {
        "ai_runs": run_metrics["total"],
        "average_execution_seconds": run_metrics["average_execution_seconds"],
        "average_execution_available": bool(run_metrics["total"]),
        "verified_ai_resolutions": run_metrics["verified_resolved"],
        "ai_resolution_accuracy": run_metrics["resolution_accuracy"],
        "verified_outcomes": run_metrics["verified_outcomes"],
        "accuracy_available": bool(run_metrics["verified_outcomes"]),
        "knowledge_reuse_rate": reuse,
        "knowledge_reuse_available": bool(results),
        "automation_success_rate": auto["success_rate"],
        "automation_attempted": auto["attempted"],
        "automation_available": bool(auto["attempted"]),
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
    created = _utc_date(inc.created_at)
    if start and created < start:
        return False
    if end and created > end:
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


def _unique_incidents(incidents: list[Incident]) -> list[Incident]:
    latest: dict[str, Incident] = {}
    for incident in incidents:
        current = latest.get(incident.number)
        if current is None or _utc_datetime(incident.updated_at) >= _utc_datetime(
            current.updated_at
        ):
            latest[incident.number] = incident
    return list(latest.values())


def _period_trend(
    incidents: list[Incident], start: date | None, end: date | None, period: str
) -> list[dict]:
    dates = [_utc_date(incident.created_at) for incident in incidents]
    if not dates:
        return []
    start = start or min(dates)
    end = end or max(dates)
    daily = incident_trend_series(incidents, start, end)
    counts: Counter[str] = Counter()
    for item in daily:
        day = date.fromisoformat(item["day"])
        if period == "weekly":
            key = (day - timedelta(days=day.weekday())).isoformat()
        elif period == "monthly":
            key = day.strftime("%Y-%m")
        else:
            key = day.isoformat()
        counts[key] += item["count"]
    return [{"period": key, "count": count} for key, count in sorted(counts.items())]


def _event_trend(
    events: list[date], start: date | None, end: date | None
) -> list[dict]:
    if start is None and events:
        start = min(events)
    if end is None and events:
        end = max(events)
    if start is None or end is None or start > end:
        return []
    counts = Counter(event for event in events if start <= event <= end)
    return [
        {
            "day": (start + timedelta(days=index)).isoformat(),
            "count": counts[start + timedelta(days=index)],
        }
        for index in range((end - start).days + 1)
    ]


def _resolution_trend(
    incidents: list[Incident], start: date | None, end: date | None
) -> list[dict]:
    return _event_trend(
        [
            _utc_date(incident.resolved_at)
            for incident in incidents
            if incident.resolved_at is not None
        ],
        start,
        end,
    )


def _escalation_trend(
    incidents: list[Incident], start: date | None, end: date | None
) -> list[dict]:
    escalation_dates = []
    for incident in incidents:
        history = incident.extended.get("history", [])
        if not isinstance(history, list):
            continue
        for event in history:
            if not isinstance(event, dict):
                continue
            action = str(event.get("action", "")).lower()
            details = str(event.get("details", "")).lower()
            if action == "escalated" or (
                action == "state_changed"
                and ("escalated" in details or "pending escalation" in details)
            ):
                timestamp = event.get("timestamp")
                if timestamp:
                    try:
                        escalation_dates.append(
                            _utc_date(datetime.fromisoformat(str(timestamp)))
                        )
                    except ValueError:
                        logger.warning(
                            "Invalid escalation timestamp for incident {}: {}",
                            incident.number,
                            timestamp,
                        )
    return _event_trend(escalation_dates, start, end)


def _team_workload(incidents: list[Incident]) -> list[dict]:
    teams: dict[str, Counter[str]] = defaultdict(Counter)
    for incident in incidents:
        team = incident.assignment_group or "Unassigned"
        teams[team][_status_key(incident)] += 1
    return [
        {
            "team": team,
            "total": sum(counts.values()),
            "open": counts["open"],
            "in_progress": counts["in_progress"],
            "resolved": counts["resolved"],
            "escalated": counts["escalated"],
        }
        for team, counts in sorted(teams.items())
    ]


def _backlog_aging(incidents: list[Incident]) -> list[dict]:
    labels = ("0-1 days", "2-7 days", "8-30 days", "31+ days")
    counts = Counter({label: 0 for label in labels})
    now = datetime.now(timezone.utc)
    for incident in incidents:
        if incident.state in _RESOLVED_STATES or incident.resolved_at:
            continue
        age_days = max(
            0,
            (_utc_datetime(now) - _utc_datetime(incident.created_at)).days,
        )
        if age_days <= 1:
            label = labels[0]
        elif age_days <= 7:
            label = labels[1]
        elif age_days <= 30:
            label = labels[2]
        else:
            label = labels[3]
        counts[label] += 1
    return [{"age": label, "count": counts[label]} for label in labels]


def _sla_metrics(incidents: list[Incident]) -> dict:
    rows = []
    for incident in incidents:
        target = incident.extended.get("sla_target_minutes")
        due_at = incident.extended.get("sla_due_at")
        if target is None and due_at is None:
            continue
        try:
            if target is not None and incident.resolved_at:
                minutes = (
                    _utc_datetime(incident.resolved_at)
                    - _utc_datetime(incident.created_at)
                ).total_seconds() / 60
                met = minutes <= float(target)
            elif due_at and incident.resolved_at:
                met = _utc_datetime(incident.resolved_at) <= _utc_datetime(
                    datetime.fromisoformat(str(due_at))
                )
            else:
                met = None
        except (TypeError, ValueError) as exc:
            logger.warning(
                "Could not evaluate SLA data for incident {}: {}",
                incident.number,
                exc,
            )
            continue
        rows.append({"incident": incident.number, "met": met})
    measured = [row["met"] for row in rows if row["met"] is not None]
    return {
        "available": bool(rows),
        "total": len(rows),
        "measured": len(measured),
        "met": sum(measured),
        "rate": sum(measured) / len(measured) if measured else None,
    }


def _ai_history_rows(results: list[AnalysisResult]) -> list[dict]:
    rows = []
    for result in _dedupe_runs(results):
        state = _run_outcome(result)
        verification = result.verification
        rows.append(
            {
                "incident": result.incident.number,
                "run_reference": f"{result.incident.number}@{_run_timestamp(result).isoformat()}",
                "started_or_completed_at": _run_timestamp(result).isoformat(),
                "analysis_outcome": state.replace("_", " ").title(),
                "verified_resolution": (
                    "Resolved"
                    if verification and verification.is_resolved
                    else "Escalated"
                    if verification and not verification.is_resolved
                    else "Not verified"
                ),
                "duration_seconds": result.duration_seconds,
                "root_cause": _root_cause_value(result.incident, result),
            }
        )
    return sorted(rows, key=lambda row: row["started_or_completed_at"], reverse=True)


def build_dashboard(
    incidents: list[Incident],
    results: list[AnalysisResult],
    start: date | None = None,
    end: date | None = None,
    priorities: set[str] | None = None,
    categories: set[str] | None = None,
    statuses: set[str] | None = None,
    teams: set[str] | None = None,
    mcp_records: list[dict] | None = None,
) -> dict:
    incidents = _unique_incidents(incidents)
    results = _dedupe_runs(results)
    incs = [
        incident
        for incident in incidents
        if _match_filters(
            incident, start, end, priorities, categories, statuses, teams
        )
    ]
    allowed = {i.number for i in incs}
    runs = [r for r in results if r.incident.number in allowed]
    previous_incidents = []
    previous_runs = []
    if start is not None and end is not None and start <= end:
        duration = (end - start).days + 1
        previous_end = start - timedelta(days=1)
        previous_start = previous_end - timedelta(days=duration - 1)
        previous_incidents = [
            incident
            for incident in incidents
            if _match_filters(
                incident,
                previous_start,
                previous_end,
                priorities,
                categories,
                statuses,
                teams,
            )
        ]
        previous_numbers = {incident.number for incident in previous_incidents}
        previous_runs = [run for run in results if run.incident.number in previous_numbers]

    if mcp_records is None:
        mcp_records = SyntheticDataStore().mcp_executions()
    auto = _automation_metrics(runs)
    run_metrics = _run_metrics(runs, incs)
    confidence_values = [
        result.verification.resolution_confidence
        for result in runs
        if result.verification is not None
    ]
    represented_run_numbers = {result.incident.number for result in runs}
    confidence_values.extend(
        confidence
        for incident in incs
        if incident.number not in represented_run_numbers
        if (confidence := _incident_resolution_confidence(incident)) is not None
    )
    trend_start = start
    trend_end = end
    if trend_start is None and incs:
        trend_start = min(_utc_date(incident.created_at) for incident in incs)
    if trend_end is None and incs:
        trend_end = max(_utc_date(incident.created_at) for incident in incs)
    filters = {
        "start": start.isoformat() if start else None,
        "end": end.isoformat() if end else None,
        "priorities": sorted(priorities) if priorities else [],
        "categories": sorted(categories) if categories else [],
        "statuses": sorted(statuses) if statuses else [],
        "teams": sorted(teams) if teams else [],
    }
    results_by_number = {result.incident.number: result for result in runs}
    aging = _backlog_aging(incs)
    sla = _sla_metrics(incs)
    root_cause = _root_cause_analytics(incs, runs)
    all_priorities = {incident.priority.value for incident in incidents}
    all_categories = {incident.category for incident in incidents}
    all_statuses = {incident.state.value for incident in incidents}
    all_teams = {incident.assignment_group for incident in incidents}
    has_dimension_filter = any(
        selected is not None and set(selected) != available
        for selected, available in (
            (priorities, all_priorities),
            (categories, all_categories),
            (statuses, all_statuses),
            (teams, all_teams),
        )
    )
    mcp = _mcp_metrics(
        runs,
        incs,
        mcp_records,
        start,
        end,
        include_unscoped=not has_dimension_filter,
    )
    current_kpis = executive_kpis(
        incs,
        runs,
        previous_incidents=previous_incidents if start is not None and end is not None else None,
        previous_results=previous_runs,
    )
    status_counts = Counter(_status_key(incident) for incident in incs)
    resolution_rate = status_counts["resolved"] / len(incs) if incs else 0.0
    previous_resolved_rate = (
        sum(_status_key(incident) == "resolved" for incident in previous_incidents)
        / len(previous_incidents)
        if previous_incidents
        else 0.0
    )
    return {
        "total": len(incs),
        "open": status_counts["open"],
        "in_progress": status_counts["in_progress"],
        "resolved": status_counts["resolved"],
        "escalated": status_counts["escalated"],
        "status_distribution": [
            {"status": label, "count": status_counts[key]}
            for key, label in (
                ("open", "Open"),
                ("in_progress", "In Progress"),
                ("resolved", "Resolved"),
                ("escalated", "Escalated"),
            )
        ],
        "kpis": current_kpis,
        "trend": incident_trend_series(incs, trend_start, trend_end),
        "trend_daily": _period_trend(incs, trend_start, trend_end, "daily"),
        "trend_weekly": _period_trend(incs, trend_start, trend_end, "weekly"),
        "trend_monthly": _period_trend(incs, trend_start, trend_end, "monthly"),
        "status_series": status_over_time(incs, trend_start, trend_end),
        "resolution_trend": _resolution_trend(incs, start, end),
        "escalation_trend": _escalation_trend(incs, start, end),
        "priority": priority_distribution(incs),
        "category": category_distribution(incs),
        "outcomes": _outcome_split(incs, runs),
        "team_workload": _team_workload(incs),
        "backlog_aging": aging,
        "backlog": sum(row["count"] for row in aging),
        "sla": sla,
        "agent_times": _agent_execution_times(runs),
        "confidence_avg": (
            round(sum(confidence_values) / len(confidence_values), 3)
            if confidence_values
            else 0.0
        ),
        "confidence_buckets": _confidence_buckets(runs, incidents=incs),
        "knowledge": _knowledge_metrics(runs),
        "automation": auto,
        "analyzed": len(runs),
        "ai": run_metrics,
        "ai_history": _ai_history_rows(runs),
        "agent_effectiveness": _agent_effectiveness(runs),
        "mcp": mcp,
        "root_cause": root_cause,
        "business": business_insights(incs, runs),
        "resolution_rate": resolution_rate,
        "comparison": {
            "available": start is not None and end is not None,
            "previous_start": (
                (start - timedelta(days=(end - start).days + 1)).isoformat()
                if start is not None and end is not None and start <= end
                else None
            ),
            "previous_end": (
                (start - timedelta(days=1)).isoformat()
                if start is not None and end is not None and start <= end
                else None
            ),
            "resolution_rate": previous_resolved_rate,
            "incident_count": len(previous_incidents),
            "ai": _run_metrics(previous_runs, previous_incidents),
            "automation": _automation_metrics(previous_runs),
        },
        "filters": filters,
        "incident_count": len(incs),
        "run_count": len(runs),
        "selected_incidents": incs,
        "selected_runs": runs,
        "run_by_incident": results_by_number,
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
    """One current incident row with its latest persisted analysis reference."""
    incs = [
        incident
        for incident in _unique_incidents(incidents)
        if _match_filters(
            incident, start, end, priorities, categories, statuses, teams
        )
    ]
    by_number = {
        result.incident.number: result for result in _latest_runs(results)
    }
    rows = []
    for inc in incs:
        res = by_number.get(inc.number)
        mttr = (
            round(
                (
                    _utc_datetime(inc.resolved_at)
                    - _utc_datetime(inc.created_at)
                ).total_seconds()
                / 60,
                1,
            )
            if inc.resolved_at and inc.created_at
            else None
        )
        verified = (
            _verified_resolution(res)
            if res
            else _incident_verified_resolution(inc)
        )
        confidence = (
            res.verification.resolution_confidence
            if res and res.verification is not None
            else _incident_resolution_confidence(inc)
        )
        if inc.state in _RESOLVED_STATES or inc.resolved_at:
            outcome = (
                "Verified AI resolution"
                if verified is True
                else "Resolved; AI outcome unverified"
            )
        elif inc.state in _PENDING_STATES or verified is False:
            outcome = "Escalated"
        else:
            outcome = "Unresolved"
        root_cause = _root_cause_value(inc, res)
        primary_error = (
            res.log_analysis.primary_error.message
            if res and res.log_analysis.primary_error
            else ""
        )
        rows.append(
            {
                "Incident": inc.number,
                "Title": inc.title,
                "Priority": inc.priority.value,
                "Category": inc.category,
                "Status": inc.state.value,
                "Assigned_Team": inc.assignment_group,
                "Assigned_To": inc.assigned_to,
                "Resolution_Outcome": outcome,
                "Created": _utc_datetime(inc.created_at).isoformat(),
                "Last_Updated": _utc_datetime(inc.updated_at).isoformat(),
                "Resolved_At": (
                    _utc_datetime(inc.resolved_at).isoformat()
                    if inc.resolved_at
                    else ""
                ),
                "MTTR_Minutes": mttr if mttr is not None else "",
                "AI_Run_Reference": (
                    f"{res.incident.number}@{_run_timestamp(res).isoformat()}"
                    if res
                    else ""
                ),
                "AI_Execution_Outcome": _run_outcome(res) if res else "",
                "AI_Resolution_Confidence": (
                    round(confidence, 3) if confidence is not None else ""
                ),
                "AI_Verified_Resolution": verified if verified is not None else "",
                "Root_Cause": root_cause,
                "Recommended_Resolutions": (
                    "; ".join(
                        item.action for item in res.resolution.recommendations
                    )
                    if res and res.resolution.recommendations
                    else ""
                ),
                "Primary_Log_Error": primary_error,
                "Escalation_Team": inc.escalation_team,
                "Escalation_Reason": inc.escalation_reason,
                "Remediation_Status": (
                    inc.remediation.status if inc.remediation else ""
                ),
                "Docs_Retrieved": len(res.knowledge.hits) if res else "",
                "Automation_Steps": len(res.automation.steps) if res else "",
                "Execution_Seconds": round(res.duration_seconds, 2) if res else "",
            }
        )
    return rows
