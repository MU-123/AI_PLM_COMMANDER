"""Commander agent.

The orchestrating brain: reads the incident, sequences the specialised
agents, streams timeline events and finally patches the ServiceNow incident
with the AI analysis, work notes, recommendations and RCA.
"""

from __future__ import annotations

import asyncio
import time
from typing import Callable

from loguru import logger

from plm_commander.agents.automation import AutomationRunner
from plm_commander.agents.base import Agent
from plm_commander.agents.escalation import EscalationRunner
from plm_commander.agents.incident_analysis import IncidentAnalysisRunner
from plm_commander.agents.knowledge_rag import KnowledgeRagRunner, MCPKnowledgeRagAgent
from plm_commander.agents.log_analysis import LogAnalysisRunner
from plm_commander.agents.report import ReportRunner
from plm_commander.agents.resolution import ResolutionRunner
from plm_commander.agents.root_cause import RootCauseRunner
from plm_commander.agents.state import AgentStateMachine
from plm_commander.agents.verification import VerificationRunner
from plm_commander.config import settings
from plm_commander.events import bus
from plm_commander.integrations.mocks import MockEmail
from plm_commander.mcp.manager import MCPConnectionError, MCPManager
from plm_commander.models import (
    AgentExecutionState,
    AnalysisResult,
    ApprovalDecision,
    ApprovalStatus,
    AutomationResult,
    AutomationStep,
    EventStatus,
    Incident,
    IncidentState,
    LogAnalysisResult,
    MCPServerStatus,
    MCPToolInvocation,
    RemediationExecution,
)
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
        mcp_manager: MCPManager | None = None,
        mcp_enabled: bool | None = None,
        approval_required: bool | None = None,
    ) -> None:
        supplied_service_now = service_now is not None
        self.service_now = service_now or MockServiceNow()
        self._emit = emit or self._emit_default
        self._build_rag_index = build_rag_index
        self._store = store
        self._mcp_manager = mcp_manager
        self.mcp_enabled = (
            mcp_enabled
            if mcp_enabled is not None
            else (
                mcp_manager is not None
                or (settings.mcp_enabled and not supplied_service_now)
            )
        )
        if self.mcp_enabled and self._mcp_manager is None:
            self._mcp_manager = MCPManager()
        self.approval_required = (
            approval_required
            if approval_required is not None
            else settings.mcp_approval_required
        )
        self.state_machine = AgentStateMachine()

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
        if self.mcp_enabled:
            return self._run_mcp_incident(incident)
        return self._run_direct_incident(incident)

    def _run_direct_incident(self, incident: Incident) -> AnalysisResult:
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

    def _run_mcp_incident(self, incident: Incident) -> AnalysisResult:
        """Execute the pipeline with MCP-backed fetch, logs, RAG and patch-back."""
        bus.clear()
        start = time.perf_counter()
        self.state_machine.reset()
        self._trace(self.name, "started", "Commander MCP workflow started", incident.number)

        ctx, statuses, history = asyncio.run(self._mcp_prepare(incident.number))
        ctx.mcp_statuses = statuses
        ctx.mcp_history = history
        self._transition(
            ctx,
            AgentExecutionState.FETCHING,
            "ServiceNow MCP",
            "Incident fetched through MCP",
        )

        ctx = self._run_agent(ctx, IncidentAnalysisRunner(emit=self._trace))
        self._transition(
            ctx,
            AgentExecutionState.ANALYZING,
            "Incident Analysis",
            "Incident classified",
        )
        self._transition(
            ctx,
            AgentExecutionState.RETRIEVING,
            "Knowledge MCP",
            f"Agentic RAG completed in {len(ctx.knowledge.attempts)} attempt(s)",
        )

        ctx = self._run_agent(ctx, RootCauseRunner(emit=self._trace))
        self._transition(
            ctx,
            AgentExecutionState.ROOT_CAUSE,
            "Root Cause Analysis",
            ctx.root_cause.cause,
        )
        ctx = self._run_agent(ctx, ResolutionRunner(emit=self._trace))
        self._transition(
            ctx,
            AgentExecutionState.RESOLUTION,
            "Resolution Recommendation",
            "Ranked recommendations generated",
        )

        if self.approval_required:
            selected_action = (
                ctx.resolution.recommendations[0].action
                if ctx.resolution.recommendations
                else ""
            )
            ctx.approval = ApprovalDecision(
                status=ApprovalStatus.AWAITING,
                selected_action=selected_action,
            )
            ctx.approval_status = "awaiting_engineer_approval"
            ctx.incident.approval = ctx.approval
            ctx.incident.lifecycle_status = "awaiting_approval"
            pending_payload = ctx.model_dump(mode="json")
            ctx.incident.extended["analysis_result"] = pending_payload
            ctx.approval_status = "awaiting_engineer_approval"
            self._transition(
                ctx,
                AgentExecutionState.AWAITING_APPROVAL,
                "Commander",
                "Engineer approval required before mock remediation",
            )
            statuses, history = asyncio.run(self._mcp_store_pending(ctx))
            ctx.mcp_statuses = statuses
            ctx.mcp_history = history
            return self._finalize_mcp_context(ctx, start)

        ctx = self._run_agent(ctx, AutomationRunner(emit=self._trace))
        self._transition(
            ctx,
            AgentExecutionState.REMEDIATING,
            "Automation",
            ctx.automation.mode,
        )
        ctx = self._run_agent(ctx, VerificationRunner(emit=self._trace))
        self._transition(
            ctx,
            AgentExecutionState.VERIFYING,
            "Incident Verification",
            ctx.verification.detail,
        )

        if ctx.verification.is_resolved:
            ctx = self._run_agent(ctx, ReportRunner(emit=self._trace))
            self._transition(
                ctx,
                AgentExecutionState.REPORTING,
                "Report Generation",
                "RCA report generated",
            )
        else:
            ctx = self._run_agent(ctx, EscalationRunner(emit=self._trace))
            self._transition(
                ctx,
                AgentExecutionState.ESCALATING,
                "Escalation",
                ctx.escalation.reason,
            )
            ctx = self._run_agent(ctx, ReportRunner(emit=self._trace))
            self._transition(
                ctx,
                AgentExecutionState.REPORTING,
                "Report Generation",
                "Escalated RCA report generated",
            )

        if settings.auto_patch_servicenow:
            ctx, statuses, history = asyncio.run(self._mcp_patch(ctx))
            ctx.mcp_statuses = statuses
            ctx.mcp_history = history
            self._transition(
                ctx,
                AgentExecutionState.PATCHING,
                "ServiceNow MCP",
                "Incident synchronized through MCP",
            )
        else:
            self._transition(
                ctx,
                AgentExecutionState.PATCHING,
                "ServiceNow MCP",
                "ServiceNow patch-back disabled",
            )

        final_state = (
            AgentExecutionState.COMPLETED
            if ctx.verification.is_resolved
            else AgentExecutionState.ESCALATED
        )
        self._transition(
            ctx,
            final_state,
            "Commander",
            "MCP workflow completed",
        )
        return self._finalize_mcp_context(ctx, start)

    def resume_incident(
        self,
        incident_number: str,
        approved: bool,
        engineer: str = "",
        reason: str = "",
    ) -> AnalysisResult:
        """Resume a paused MCP workflow after an explicit approval decision."""
        if not self.mcp_enabled:
            raise RuntimeError("Human approval resume is available for MCP workflows")
        return asyncio.run(
            self._mcp_resume(incident_number, approved, engineer, reason)
        )

    async def _mcp_store_pending(
        self,
        ctx: AnalysisResult,
    ) -> tuple[list[MCPServerStatus], list[MCPToolInvocation]]:
        manager = self._mcp_manager or MCPManager()
        async with manager:
            await manager.invoke(
                "servicenow",
                "update_incident",
                {"incident": ctx.incident.model_dump(mode="json")},
                agent="Commander Agent",
            )
            await manager.invoke(
                "servicenow",
                "add_work_notes",
                {
                    "number": ctx.incident.number,
                    "text": (
                        "Recommendation generated; awaiting engineer approval "
                        "before mock remediation."
                    ),
                },
                agent="Commander Agent",
            )
            statuses = [
                status.model_copy(deep=True) for status in manager.statuses
            ]
            history = manager.history
        return statuses, history

    async def _mcp_resume(
        self,
        incident_number: str,
        approved: bool,
        engineer: str,
        reason: str,
    ) -> AnalysisResult:
        manager = self._mcp_manager or MCPManager()
        async with manager:
            payload = await manager.invoke(
                "servicenow",
                "get_incident",
                {"number": incident_number},
                agent="Commander Agent",
            )
            incident = Incident.model_validate(payload)
            pending = incident.extended.get("analysis_result")
            if not pending:
                raise RuntimeError(
                    f"Incident {incident_number} has no pending analysis context"
                )
            ctx = AnalysisResult.model_validate(pending)
            ctx.incident = incident
            self.state_machine.restore(
                AgentExecutionState.AWAITING_APPROVAL,
                ctx.execution_history,
            )

            submitted = await manager.invoke(
                "servicenow",
                "submit_approval",
                {
                    "number": incident_number,
                    "approved": approved,
                    "selected_action": (
                        ctx.resolution.recommendations[0].action
                        if ctx.resolution.recommendations
                        else ""
                    ),
                    "engineer": engineer,
                    "reason": reason,
                },
                agent="Commander Agent",
            )
            incident = Incident.model_validate(submitted)
            ctx.incident = incident
            ctx.approval = incident.approval
            ctx.approval_status = "approved" if approved else "rejected"
            ctx.approval_decision = "approved" if approved else "rejected"
            statuses = [
                status.model_copy(deep=True) for status in manager.statuses
            ]
            history = manager.history

        ctx.mcp_statuses = statuses
        ctx.mcp_history = history
        start = time.perf_counter()

        if not approved:
            ctx.incident.escalation_reason = (
                reason or "Engineer rejected the proposed mock remediation."
            )
            ctx = self._run_agent(ctx, EscalationRunner(emit=self._trace))
            self._transition(
                ctx,
                AgentExecutionState.ESCALATING,
                "Escalation",
                ctx.escalation.reason,
            )
            ctx = self._run_agent(ctx, ReportRunner(emit=self._trace))
            self._transition(
                ctx,
                AgentExecutionState.REPORTING,
                "Report Generation",
                "Rejected remediation RCA generated",
            )
            ctx, statuses, history = await self._mcp_patch(ctx)
            ctx.mcp_statuses = statuses
            ctx.mcp_history = history
            self._transition(
                ctx,
                AgentExecutionState.PATCHING,
                "ServiceNow MCP",
                "Rejected lifecycle synchronized",
            )
            self._transition(
                ctx,
                AgentExecutionState.ESCALATED,
                "Commander",
                "Engineer rejected remediation; incident escalated",
            )
            return self._finalize_mcp_context(ctx, start)

        self._transition(
            ctx,
            AgentExecutionState.REMEDIATING,
            "Automation",
            "Approved mock remediation executing",
        )
        manager = self._mcp_manager or MCPManager()
        async with manager:
            try:
                remediation_payload = await manager.invoke(
                    "plm_operations",
                    "execute_mock_remediation",
                    {
                        "incident_number": incident_number,
                        "action": ctx.approval.selected_action,
                        "approved": True,
                    },
                    agent="Automation Agent",
                )
                ctx.automation = AutomationResult(
                    mode="simulated",
                    steps=[
                        AutomationStep.model_validate(
                            remediation_payload["step"]
                        )
                    ],
                )
                ctx.remediation = RemediationExecution.model_validate(
                    remediation_payload["remediation"]
                )
            except Exception as exc:
                ctx.automation = AutomationResult(
                    mode="simulated",
                    steps=[
                        AutomationStep(
                            name=ctx.approval.selected_action,
                            status="failed",
                            detail=f"Mock remediation failed: {exc}",
                            result=False,
                        )
                    ],
                )
                ctx.remediation = RemediationExecution(
                    action=ctx.approval.selected_action,
                    status="failed",
                    approved=True,
                    mock=True,
                    error=str(exc),
                )
            statuses = [
                status.model_copy(deep=True) for status in manager.statuses
            ]
            history = manager.history
        ctx.mcp_statuses = statuses
        ctx.mcp_history = history

        ctx = self._run_agent(ctx, VerificationRunner(emit=self._trace))
        self._transition(
            ctx,
            AgentExecutionState.VERIFYING,
            "Incident Verification",
            ctx.verification.detail,
        )

        if ctx.verification.is_resolved:
            ctx = self._run_agent(ctx, ReportRunner(emit=self._trace))
            self._transition(
                ctx,
                AgentExecutionState.REPORTING,
                "Report Generation",
                "RCA report generated",
            )
        else:
            ctx = self._run_agent(ctx, EscalationRunner(emit=self._trace))
            self._transition(
                ctx,
                AgentExecutionState.ESCALATING,
                "Escalation",
                ctx.escalation.reason,
            )
            ctx = self._run_agent(ctx, ReportRunner(emit=self._trace))
            self._transition(
                ctx,
                AgentExecutionState.REPORTING,
                "Report Generation",
                "Escalated RCA report generated",
            )

        ctx, statuses, history = await self._mcp_patch(ctx)
        ctx.mcp_statuses = statuses
        ctx.mcp_history = history
        self._transition(
            ctx,
            AgentExecutionState.PATCHING,
            "ServiceNow MCP",
            "Approved lifecycle synchronized",
        )
        final_state = (
            AgentExecutionState.COMPLETED
            if ctx.verification.is_resolved
            else AgentExecutionState.ESCALATED
        )
        self._transition(
            ctx,
            final_state,
            "Commander",
            "Approved lifecycle completed",
        )
        return self._finalize_mcp_context(ctx, start)

    def _finalize_mcp_context(
        self,
        ctx: AnalysisResult,
        start: float,
    ) -> AnalysisResult:
        ctx.agent_state = self.state_machine.current
        ctx.execution_history = self.state_machine.history
        ctx.duration_seconds = round(time.perf_counter() - start, 3)
        ctx.timeline = bus.snapshot()
        return ctx

    async def _mcp_prepare(self, incident_number: str):
        manager = self._mcp_manager or MCPManager()
        async with manager:
            failed = [s.name for s in manager.statuses if s.status != "connected"]
            if failed:
                raise MCPConnectionError(
                    f"MCP server connection failed: {', '.join(failed)}"
                )
            payload = await manager.invoke(
                "servicenow",
                "get_incident",
                {"number": incident_number},
                agent="Commander Agent",
            )
            incident = Incident.model_validate(payload)
            log_payload = await manager.invoke(
                "plm_operations",
                "analyze_application_logs",
                {"incident_number": incident_number},
                agent="Log Analysis Agent",
            )
            monitoring_payload = await manager.invoke(
                "plm_operations",
                "get_monitoring_diagnostics",
                {"incident_number": incident_number},
                agent="Commander Agent",
            )
            incident.extended["monitoring_diagnostics"] = monitoring_payload
            ctx = AnalysisResult(
                incident=incident,
                log_analysis=LogAnalysisResult.model_validate(log_payload),
            )
            rag_agent = MCPKnowledgeRagAgent(manager=manager)
            ctx = await rag_agent.run_async(ctx)
            statuses = [status.model_copy(deep=True) for status in manager.statuses]
            history = manager.history
        return ctx, statuses, history

    async def _mcp_patch(self, ctx: AnalysisResult):
        manager = self._mcp_manager or MCPManager()
        async with manager:
            analysis_payload = self._build_analysis_payload(ctx)
            incident = ctx.incident
            if ctx.approval:
                incident.approval = ctx.approval
            if ctx.remediation:
                incident.remediation = ctx.remediation
            if ctx.remediation:
                incident.lifecycle_status = ctx.remediation.status
            elif ctx.approval:
                incident.lifecycle_status = ctx.approval.status.value
            if ctx.escalation:
                incident.escalation_team = ctx.escalation.recommended_team
                incident.escalation_reason = ctx.escalation.reason
            incident.ai_analysis = analysis_payload
            final_state = (
                IncidentState.RESOLVED
                if ctx.verification and ctx.verification.is_resolved
                else IncidentState.PENDING_ESCALATION
            )
            incident.state = final_state
            if final_state == IncidentState.RESOLVED:
                incident.resolved_at = incident.updated_at

            updated = await manager.invoke(
                "servicenow",
                "update_incident",
                {"incident": incident.model_dump(mode="json")},
                agent="Commander Agent",
            )
            incident = Incident.model_validate(updated)
            note = (
                "PLM Commander AI copilot completed analysis."
                f" Suggested first action: "
                f"{ctx.resolution.recommendations[0].action if ctx.resolution.recommendations else 'n/a'}."
            )
            updated = await manager.invoke(
                "servicenow",
                "add_work_notes",
                {"number": incident.number, "text": note},
                agent="Commander Agent",
            )
            incident = Incident.model_validate(updated)
            updated = await manager.invoke(
                "servicenow",
                "update_incident_state",
                {"number": incident.number, "state": final_state.value},
                agent="Commander Agent",
            )
            incident = Incident.model_validate(updated)
            ctx.incident = incident
            await manager.invoke(
                "plm_operations",
                "get_monitoring_diagnostics",
                {"incident_number": incident.number},
                agent="Commander Agent",
            )

            if final_state == IncidentState.PENDING_ESCALATION:
                issue = await manager.invoke(
                    "plm_operations",
                    "create_synthetic_jira_issue",
                    {
                        "incident_number": incident.number,
                        "summary": f"Investigate {incident.title}",
                        "description": (
                            ctx.escalation.reason
                            if ctx.escalation
                            else ctx.root_cause.cause
                        ),
                        "priority": incident.priority.value,
                    },
                    agent="Commander Agent",
                )
                await manager.invoke(
                    "plm_operations",
                    "assign_synthetic_jira_issue",
                    {
                        "issue_key": issue["issue_key"],
                        "engineer": "Alex Rivera",
                    },
                    agent="Commander Agent",
                )
                await manager.invoke(
                    "plm_operations",
                    "add_synthetic_jira_comment",
                    {
                        "issue_key": issue["issue_key"],
                        "comment": (
                            f"Linked to {incident.number}. "
                            f"Root cause: {ctx.root_cause.cause}"
                        ),
                    },
                    agent="Commander Agent",
                )
            await manager.invoke(
                "plm_operations",
                "send_synthetic_incident_notification",
                {
                    "incident_number": incident.number,
                },
                agent="Commander Agent",
            )
            if final_state == IncidentState.PENDING_ESCALATION:
                await manager.invoke(
                    "plm_operations",
                    "generate_synthetic_escalation_notification",
                    {"incident_number": incident.number},
                    agent="Commander Agent",
                )
            MockEmail().send(
                "plm-support@example.com",
                f"[PLM Commander] RCA ready for {incident.number}",
                ctx.report.to_markdown() if ctx.report else "",
            )
            statuses = [status.model_copy(deep=True) for status in manager.statuses]
            history = manager.history
        return ctx, statuses, history

    def _transition(
        self,
        ctx: AnalysisResult,
        state: AgentExecutionState,
        agent: str,
        detail: str,
    ) -> None:
        record = self.state_machine.transition(
            state,
            agent,
            detail,
            status=EventStatus.COMPLETED,
        )
        ctx.execution_history = self.state_machine.history
        ctx.agent_state = state
        self._trace(agent, EventStatus.RUNNING.value, detail, ctx.incident.number)
        self._trace(agent, EventStatus.COMPLETED.value, detail, ctx.incident.number)

    def _build_analysis_payload(self, ctx: AnalysisResult) -> dict:
        top = ctx.resolution.recommendations[0] if ctx.resolution.recommendations else None
        return {
            "what_happened": ctx.incident_analysis.get("what_happened", ""),
            "affected_applications": ctx.incident_analysis.get("affected_applications", []),
            "primary_module": ctx.incident_analysis.get("primary_module", ""),
            "severity": ctx.incident_analysis.get("severity", ""),
            "log_summary": ctx.log_analysis.summary,
            "root_cause": ctx.root_cause.model_dump(mode="json") if ctx.root_cause else None,
            "recommendations": [
                recommendation.model_dump(mode="json")
                for recommendation in ctx.resolution.recommendations
            ],
            "automation": ctx.automation.model_dump(mode="json"),
            "verification": ctx.verification.model_dump(mode="json") if ctx.verification else None,
            "escalation": ctx.escalation.model_dump(mode="json") if ctx.escalation else None,
            "report_markdown": ctx.report.to_markdown() if ctx.report else "",
            "ai_confidence": ctx.root_cause.confidence if ctx.root_cause else 0.0,
            "top_recommendation": top.action if top else "",
            "approval": ctx.approval.model_dump(mode="json") if ctx.approval else None,
            "remediation": (
                ctx.remediation.model_dump(mode="json")
                if ctx.remediation
                else None
            ),
        }

    # ------------------------------------------------------------------
    def _patch_servicenow(self, ctx: AnalysisResult) -> None:
        sn = self.service_now
        number = ctx.incident.number
        top = ctx.resolution.recommendations[0] if ctx.resolution.recommendations else None

        analysis_payload = self._build_analysis_payload(ctx)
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
        if ctx.escalation:
            current = sn.get_incident(number)
            if current is not None:
                current.escalation_team = ctx.escalation.recommended_team
                current.escalation_reason = ctx.escalation.reason
                sn.update_incident(current)
        final_state = (
            IncidentState.RESOLVED
            if ctx.verification and ctx.verification.is_resolved
            else IncidentState.PENDING_ESCALATION
        )
        sn.set_state(number, final_state)

        # Notify stakeholders through the shared persistent synthetic store.
        from plm_commander.services.synthetic_data import SyntheticDataStore

        integrations = SyntheticDataStore()
        stored_incident = sn.get_incident(number)
        if stored_incident is not None:
            payload = stored_incident.model_dump(mode="json")
            integrations.sync_incident(payload)
            integrations.monitoring_diagnostics(payload)
            if ctx.verification and not ctx.verification.is_resolved:
                integrations.create_jira_issue(
                    payload,
                    f"Investigate {stored_incident.title}",
                    ctx.escalation.reason if ctx.escalation else "",
                    stored_incident.priority.value,
                )
            integrations.add_teams_message(
                payload,
                "SupportPilot",
                f"Incident {number} is {final_state.value}. "
                f"Finding: {ctx.root_cause.cause if ctx.root_cause else stored_incident.title}. "
                f"Recommended action: {top.action if top else 'diagnostics are in progress'}.",
            )
            if ctx.verification and not ctx.verification.is_resolved:
                integrations.add_teams_message(
                    payload,
                    "SupportPilot Escalation",
                    f"Escalation for {number}: "
                    f"{stored_incident.escalation_reason or 'Further investigation required'}.",
                )
        MockEmail().send(
            "plm-support@example.com",
            f"[PLM Commander] RCA ready for {number}",
            ctx.report.to_markdown() if ctx.report else "",
        )
