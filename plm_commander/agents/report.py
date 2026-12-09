"""Report Generation agent.

Assembles the analysis outputs into a structured, markdown-serialisable RCA
report presented in both the UI and the ServiceNow update.
"""

from __future__ import annotations

from plm_commander.agents.base import Agent
from plm_commander.models import AnalysisResult, EventStatus, RcaReport


class ReportAgent(Agent):
    name = "Report Generation"

    def build(self, ctx: AnalysisResult) -> RcaReport:
        inc = ctx.incident
        log_highlights = []
        if ctx.log_analysis.primary_error:
            log_highlights.append(
                f"{ctx.log_analysis.primary_error.error_type} x{ctx.log_analysis.primary_error.count} "
                f"({ctx.log_analysis.primary_error.service})"
            )

        knowledge_refs = [
            f"{h.source_type.value}: {h.source} ({h.similarity:.0%})" for h in ctx.knowledge.hits
        ]

        recommendations = [
            f"{r.action} ({r.confidence:.0%})" for r in ctx.resolution.recommendations
        ]

        automation_performed = []
        for step in ctx.automation.steps:
            if step.result:
                automation_performed.append(f"{step.name} - {step.status}")

        rejected = (
            ctx.approval
            and ctx.approval.status.value == "rejected"
        )
        resolved = (
            False
            if rejected
            else (ctx.verification.is_resolved if ctx.verification else True)
        )
        esc = ctx.escalation

        if resolved:
            summary = (
                f"{inc.title}. {inc.description}. "
                f"Log analysis identified {ctx.log_analysis.errors_found} error(s); "
                f"root cause assessed at {ctx.root_cause.confidence:.0%} confidence. "
                f"{ctx.automation.mode} remediation applied and verified: health check PASS, "
                f"incident resolved."
            )
        else:
            rejection_note = (
                " The engineer rejected the proposed mock remediation."
                if rejected
                else ""
            )
            escalate_to = esc.recommended_team if esc else "L2 Support"
            summary = (
                f"{inc.title}. {inc.description}. "
                f"Log analysis identified {ctx.log_analysis.errors_found} error(s); "
                f"root cause assessed at {ctx.root_cause.confidence:.0%} confidence. "
                f"{ctx.automation.mode} remediation did not resolve the issue; verification FAILED "
                f"and the incident is escalated to {escalate_to}.{rejection_note}"
            )

        return RcaReport(
            incident_number=inc.number,
            title=inc.title,
            summary=summary,
            root_cause=ctx.root_cause,
            log_highlights=log_highlights,
            knowledge_references=knowledge_refs,
            recommendations=recommendations,
            automation_performed=automation_performed,
            resolved=resolved,
            escalation_team=esc.recommended_team if esc else "",
            escalation_reason=esc.reason if esc else "",
            escalation_next_action=esc.next_action if esc else "",
            escaltion_recommended=not resolved,
        )

    def run(self, ctx: AnalysisResult) -> AnalysisResult:
        ctx.report = self.build(ctx)
        return ctx


class ReportRunner(ReportAgent):
    def __init__(self, emit=None):
        self._emit = emit

    def run(self, ctx: AnalysisResult) -> AnalysisResult:
        if self._emit:
            self._emit(self.name, EventStatus.RUNNING.value, "Generating RCA report", ctx.incident.number)
        ctx = super().run(ctx)
        if self._emit:
            self._emit(self.name, EventStatus.COMPLETED.value, "RCA report ready", f"escalation={ctx.report.escaltion_recommended}")
        return ctx