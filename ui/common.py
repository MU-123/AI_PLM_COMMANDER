"""Shared UI helpers: theming, session state, orchestration access."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import streamlit as st

from plm_commander.config import settings
from plm_commander.events import bus
from plm_commander.models import AnalysisResult, Incident
from plm_commander.servicenow.seed import seed
from plm_commander.services.analytics import (
    analysis_run_key,
    load_run_results,
    save_run_result,
)
from plm_commander.services.orchestrator import Orchestrator

CSS_PATH = Path(__file__).parent / "theme" / "style.css"


def load_css() -> None:
    css = CSS_PATH.read_text(encoding="utf-8")
    st.markdown(
        f"<style>{css}</style>",
        unsafe_allow_html=True,
    )

# ---------------------------------------------------------------------------
# Background analysis runs
#
# Analysis runs in a worker thread so the UI can present a step-by-step,
# event-driven execution instead of showing all results at once. The worker
# only talks to the shared orchestrator + event bus (no st.session_state),
# and publishes the finished AnalysisResult into this registry.
# ---------------------------------------------------------------------------
_RUNS: dict[str, dict] = {}


def get_orchestrator() -> Orchestrator:
    if "orch" not in st.session_state:
        orch = Orchestrator()
        # Seed the shared singleton store only when it is empty, so analysis
        # updates written by worker threads are never overwritten by a reset.
        if not orch.commander.service_now.list_incidents():
            seed(orch.commander.service_now)
        st.session_state["orch"] = orch
    return st.session_state["orch"]


def get_incidents() -> list[Incident]:
    return get_orchestrator().incidents()


def get_backend_incident(number: str) -> Incident | None:
    """Read one incident from the shared mock backend."""
    return get_orchestrator().get_incident(number)


def start_analysis(number: str) -> bool:
    """Kick off a background analysis run for an incident."""
    if _RUNS.get(number, {}).get("status") == "running":
        return False
    st.session_state["run_number"] = number
    st.session_state["playback_index"] = 0
    st.session_state["_poll"] = 0
    _RUNS[number] = {"status": "running", "number": number, "result": None, "error": None}
    threading.Thread(target=_analysis_worker, args=(number,), daemon=True).start()
    return True


def _analysis_worker(number: str) -> None:
    try:
        orch = Orchestrator(persist_history=False)
        time.sleep(0.5)  # simulated ServiceNow fetch latency
        result = orch.analyze(number)
        # prepend the explicit ServiceNow fetch step to the final timeline
        result.timeline = [
            {"agent": "ServiceNow", "status": "running", "message": "Fetching incident from ServiceNow...",
             "detail": f"Requesting incident {number} from mock instance", "ts": "fetch", "index": -2, "duration_ms": None},
            {"agent": "ServiceNow", "status": "completed", "message": "Incident fetched",
             "detail": f"Incident {number} received from ServiceNow", "ts": "fetch", "index": -1, "duration_ms": None},
        ] + list(result.timeline)
        save_run_result(result)
        _RUNS[number] = {"status": "done", "number": number, "result": result, "error": None}
    except Exception as exc:  # surface the failure in the UI
        _RUNS[number] = {"status": "error", "number": number, "result": None, "error": str(exc)}


def completed_runs() -> list[AnalysisResult]:
    """All persisted AI runs, merged with unique live results this session.

    Persisted run history keeps the analytics dashboard populated across app
    restarts; an identical live/persisted snapshot is returned only once.
    """
    by_key = {analysis_run_key(result): result for result in load_run_results()}
    for run in _RUNS.values():
        res = run.get("result")
        if run.get("status") == "done" and res is not None:
            by_key[analysis_run_key(res)] = res
    return list(by_key.values())


def get_run(number: str | None = None) -> dict | None:
    key = number or st.session_state.get("run_number")
    return _RUNS.get(key) if key else None


# ---------------------------------------------------------------------------
# Workflow stage model (the sequential steps shown in Live Execution)
# ---------------------------------------------------------------------------
_STAGE_SPECS = [
    ("fetch", "Incident Fetched", lambda e: e.get("agent") == "ServiceNow"),
    ("incident_analysis", "Incident Analysis", lambda e: e.get("agent") == "Incident Analysis"),
    ("log_analysis", "Log Analysis", lambda e: e.get("agent") == "Log Analysis"),
    ("knowledge", "Knowledge Retrieval", lambda e: e.get("agent") == "Knowledge RAG"),
    ("root_cause", "Root Cause Analysis", lambda e: e.get("agent") == "Root Cause Analysis"),
    ("resolution", "Resolution Recommendation", lambda e: e.get("agent") == "Resolution Recommendation"),
    ("automation", "Automation", lambda e: e.get("agent") == "Automation"),
    ("verification", "Verification", lambda e: e.get("agent") == "Incident Verification"),
    ("servicenow_update", "ServiceNow Update", lambda e: e.get("agent") == "Commander" and "ServiceNow updated" in e.get("message", "")),
    ("rca", "RCA Report", lambda e: e.get("agent") == "Report Generation"),
]

STAGE_LABELS = [label for _, label, _ in _STAGE_SPECS]


def build_stages(timeline: list[dict]) -> list[dict]:
    """Map the raw timeline onto the ten user-facing workflow stages."""
    stages: list[dict] = []
    for key, label, matcher in _STAGE_SPECS:
        evs = [e for e in timeline if matcher(e)]
        done = any(e.get("status") == "completed" for e in evs)
        detail = next((e.get("message", "") for e in evs if e.get("status") == "completed"), "")
        if key == "fetch":
            detail = "Incident fetched"
        if key == "servicenow_update":
            detail = "Work Notes Updated"
        if key == "rca":
            detail = "Generated"
        stages.append({"key": key, "label": label, "completed": done, "detail": detail})
    return stages


def run_analysis(number: str):
    """Run the pipeline synchronously and cache the result in session state."""
    with st.spinner("Running SupportPilot agents..."):
        result = get_orchestrator().analyze(number)
        st.session_state["result"] = result
        st.session_state["active"] = number


def run_analysis_from_servicenow(number: str):
    """Simulate the ServiceNow -> Commander handoff with visible loading steps."""
    orch = get_orchestrator()
    with st.status("Fetching incident from ServiceNow...", expanded=True) as status:
        status.update(label=f"Fetching incident {number} from ServiceNow...", state="running")
        incident = orch.commander.service_now.get_incident(number)
        status.write(f"Incident {number} '{incident.title}' received from ServiceNow." if incident else "Incident not found.")
        status.update(label="Launching Commander Agent...", state="running")
        result = orch.analyze(number)
        status.write(f"Commander analysis complete for {number}.")
        status.update(label="AI analysis complete", state="complete")
    st.session_state["result"] = result
    st.session_state["active"] = number
    return result


def active_result() -> AnalysisResult | None:
    res = st.session_state.get("result")
    if res is not None:
        return res
    run = get_run()
    if run and run.get("status") == "done":
        return run.get("result")
    return None


def submit_approval(
    number: str,
    approved: bool,
    engineer: str = "",
    reason: str = "",
) -> AnalysisResult:
    """Submit an engineer decision and cache the resumed result."""
    result = get_orchestrator().submit_approval(
        number,
        approved=approved,
        engineer=engineer,
        reason=reason,
    )
    st.session_state["result"] = result
    st.session_state["active"] = number
    _RUNS[number] = {
        "status": "done",
        "number": number,
        "result": result,
        "error": None,
    }
    return result


def render_header(number: str | None = None) -> None:
    sub = (
        f'<span class="sub">Agentic AI running against mock ServiceNow • '
        f'Embedding: {settings.embedding_backend} • <b>{number or "no incident selected"}</b></span>'
    )
    st.markdown(
        f'<div class="plm-header"><h1>SupportPilot</h1>{sub}</div>',
        unsafe_allow_html=True,
    )


def render_kpi(label: str, value: str, cls: str = "") -> None:
    st.markdown(
        f'<div class="kpi"><div class="label">{label}</div>'
        f'<div class="value {cls}">{value}</div></div>',
        unsafe_allow_html=True,
    )


def render_panel(title: str, tag: str = "", content: str = "") -> None:
    st.markdown(
        f'<div class="panel"><h3>{title} <span class="tag">{tag}</span></h3>'
        f"{content}</div>",
        unsafe_allow_html=True,
    )


def set_page(name: str) -> None:
    from ui.views import PAGE_ALIASES, VIEWS

    if name in PAGE_ALIASES:
        section, subview = PAGE_ALIASES[name]
        st.session_state["page"] = section
        st.session_state[f"subview_{section}"] = subview
    elif name in VIEWS:
        st.session_state["page"] = name
    else:
        st.session_state["page"] = "Overview"
    st.rerun()


def incident_log_path(incident) -> Path:
    """Resolve the incident-specific application log file."""
    if incident and getattr(incident, "log_file", ""):
        candidate = settings.project_dir / "data" / "logs" / incident.log_file
        if candidate.exists():
            return candidate
    return settings.log_path