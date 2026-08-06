"""Commander agent.

The orchestrating brain: reads the incident, sequences the specialised
agents, streams timeline events and finally patches the ServiceNow incident
with the AI analysis, work notes, recommendations and RCA.
"""

from __future__ import annotations

import time
from typing import Callable

from loguru import logger

from plm_commander.agents.automation import AutomationRunner
from plm_commander.agents.base import Agent
from plm_commander.agents.escalation import EscalationRunner
from plm_commander.agents.incident_analysis import IncidentAnalysisRunner
from plm_commander.agents.knowledge_rag import KnowledgeRagRunner
from plm_commander.agents.log_analysis import LogAnalysisRunner
from plm_commander.agents.report import ReportRunner
from plm_commander.agents.resolution import ResolutionRunner
from plm_commander.agents.root_cause import RootCauseRunner
from plm_commander.agents.verification import VerificationRunner
from plm_commander.config import settings
from plm_commander.events import bus
from plm_commander.integrations.mocks import MockEmail, MockJira, MockTeams
from plm_commander.models import AnalysisResult, EventStatus, Incident, IncidentState
from plm_commander.servicenow.mock_service_now import MockServiceNow

EmitFn = Callable[[str, str, str, str, float | None], None]


class Commander(Agent):
    name = "Commander"

    def __init__(
        self,
        service_now: MockServiceNow | None = None,
        emit: EmitFn | None = None,
        build_rag_index: bool = True,
        store=None,
    ) -> None:
        self.service_now = service_now or MockServiceNow()
        self._emit = emit or self._emit_default
        self._build_rag_index = build_rag_index
        self._store = store

    @staticmethod
    def _emit_default(agent: str, status: str, message: str, detail: str, duration_ms: float | None = None) -> None:
        logger.info("[{}] {} - {}", agent, status, message)

    def _trace(self, agent: str, status: str, message: str, detail: str, duration_ms: float | None = None) -> None:
        """Record a timeline event and forward to any streaming consumer."""
        bus.emit(agent, status, message, detail, duration_ms)
        self._emit(agent, status, message, detail, duration_ms)

    def _analysis_agents(self) -> list[Agent]:
        """Build the analysis agent pipeline in execution order (up to Automation)."""
        emit = self._trace
        return [
            IncidentAnalysisRunner(emit=emit),
            LogAnalysisRunner(emit=emit),
            KnowledgeRagRunner(store=self._store, emit=emit),
            RootCauseRunner(emit=emit),
            ResolutionRunner(emit=emit),
            AutomationRunner(emit=emit),
        ]

    def _run_agent(self, ctx: AnalysisResult, agent: Agent) -> AnalysisResult:
        """Run one agent with timeline tracing."""
        self._trace(agent.name, "started", f"{agent.name} started", ctx.incident.number)
        t0 = time.perf_counter()
        try:
            ctx = agent.run(ctx)
        except Exception as exc:  # agent isolation
            logger.error("Agent {} failed: {}", agent.name, exc)
            self._trace(agent.name, "failed", f"{agent.name} failed: {exc}", "")
            raise
        duration_ms = round((time.perf_counter() - t0) * 1000, 2)
        self._trace(
            agent.name,
            "completed",
            f"{agent.name} completed",
            f"{duration_ms} ms",
            duration_ms=duration_ms,
        )
        return ctx

    def run(self, ctx: AnalysisResult) -> AnalysisResult:
        """Delegate into the incident pipeline (satisfies the Agent ABC)."""
        return self.run_incident(ctx.incident)

    # ------------------------------------------------------------------
    def run_incident(self, incident: Incident) -> AnalysisResult:
        """Execute the full pipeline for a given incident."""
        from plm_commander.rag.loader import build_index
        from plm_commander.rag.vector_store import VectorStore

        self._trace(self.name, EventStatus.RUNNING.value, "Fetching incident", incident.number)
        sn_incident = self.service_now.get_incident(incident.number)
        if not sn_incident:
            raise KeyError(f"Incident {incident.number} not found in ServiceNow")
        self.service_now.set_state(sn_incident.number, IncidentState.IN_PROGRESS)

        ctx = AnalysisResult(incident=sn_incident)
        bus.clear()
        start = time.perf_counter()

        self._trace(self.name, "started", "Commander started", incident.number)

        # Ensure the ChromaDB knowledge index exists once.
        if self._build_rag_index:
            store = self._store or VectorStore()
            if store.is_empty():
                build_index(store)
            self._trace(self.name, "info", "Knowledge index ready", f"{store.count()} chunks indexed")

        for agent in self._analysis_agents():
            ctx = self._run_agent(ctx, agent)

        # --- Incident Verification & Decision --------------------------
        # After (mock) automation, verify the remediation actually worked.
        ctx = self._run_agent(ctx, VerificationRunner(emit=self._trace))

        if ctx.verification.is_resolved:
            self.service_now.set_state(ctx.incident.number, IncidentState.RESOLVED)
            self.service_now.add_work_note(
                ctx.incident.number,
                "Incident verified: health check PASS, service Running. Resolved by automation.",
            )
            self._trace(
                self.name, "completed", "Incident resolved after verification", ctx.incident.number
            )
        else:
            ctx = self._run_agent(ctx, EscalationRunner(emit=self._trace))
            self.service_now.set_state(ctx.incident.number, IncidentState.PENDING_ESCALATION)
            self.service_now.add_work_note(
                ctx.incident.number,
                f"Verification FAILED; escalated to {ctx.escalation.recommended_team}. "
                f"{ctx.escalation.reason}",
            )
            self._trace(
                self.name,
                "completed",
                f"Escalated to {ctx.escalation.recommended_team}",
                ctx.incident.number,
            )

        # --- RCA report (generated last, reflects resolved/escalated) --
        ctx = self._run_agent(ctx, ReportRunner(emit=self._trace))

        # --- ServiceNow patch-back ------------------------------------
        if settings.auto_patch_servicenow:
            self._patch_servicenow(ctx)
            self._trace(self.name, "completed", "ServiceNow updated with AI analysis", ctx.incident.number)

        ctx.duration_seconds = round(time.perf_counter() - start, 3)
        ctx.timeline = bus.snapshot()
        return ctx

    # ------------------------------------------------------------------
    def _patch_servicenow(self, ctx: AnalysisResult) -> None:
        sn = self.service_now
        number = ctx.incident.number
        top = ctx.resolution.recommendations[0] if ctx.resolution.recommendations else None

        analysis_payload = {
            "what_happened": ctx.incident_analysis.get("what_happened", ""),
            "affected_applications": ctx.incident_analysis.get("affected_applications", []),
            "primary_module": ctx.incident_analysis.get("primary_module", ""),
            "severity": ctx.incident_analysis.get("severity", ""),
            "log_summary": ctx.log_analysis.summary,
            "root_cause": ctx.root_cause.model_dump(mode="json") if ctx.root_cause else None,
            "recommendations": [r.model_dump(mode="json") for r in ctx.resolution.recommendations],
            "automation": ctx.automation.model_dump(mode="json"),
            "verification": ctx.verification.model_dump(mode="json") if ctx.verification else None,
            "escalation": ctx.escalation.model_dump(mode="json") if ctx.escalation else None,
            "report_markdown": ctx.report.to_markdown() if ctx.report else "",
            "ai_confidence": ctx.root_cause.confidence if ctx.root_cause else 0.0,
        }
        sn.set_ai_analysis(number, analysis_payload)
        optional_note = ""
        if ctx.verification and ctx.verification.is_resolved:
            optional_note = " Verified: health check PASS."
        elif ctx.escalation:
            optional_note = f" Escalated to {ctx.escalation.recommended_team}."
        sn.add_work_note(
            number,
            "PLM Commander AI copilot completed analysis."
            f" Suggested first action: {top.action if top else 'n/a'}.{optional_note}",
        )

        # Notify stakeholders (mock integrations).
        MockJira().create_incident_task(number, f"Apply AI remediation for {number}")
        MockTeams().post_to_channel(
            "PLM Support",
            f"AI analysis ready for {number}: "
            f"{ctx.root_cause.cause if ctx.root_cause else 'see report'}. "
            f"Recommended: {top.action if top else 'n/a'}",
        )
        MockEmail().send(
            "plm-support@example.com",
            f"[PLM Commander] RCA ready for {number}",
            ctx.report.to_markdown() if ctx.report else "",
        )

        final_state = (
            IncidentState.RESOLVED if ctx.verification.is_resolved else IncidentState.PENDING_ESCALATION
        )
        sn.set_state(number, final_state)