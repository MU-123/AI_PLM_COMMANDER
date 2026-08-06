"""Escalation agent.

Triggered when post-remediation verification fails. Recommends the appropriate
support team (L2/L3, Database, Network, Infrastructure, PLM Admin, ...) plus
the reason and the next action, and records the hand-off.
"""

from __future__ import annotations

from plm_commander.agents.base import Agent
from plm_commander.models import (
    AnalysisResult,
    EscalationResult,
    EventStatus,
)


class EscalationAgent(Agent):
    name = "Escalation"

    def escalate(self, ctx: AnalysisResult) -> EscalationResult:
        inc = ctx.incident
        team = inc.escalation_team or "L2 Support"
        reason = (
            inc.escalation_reason
            or "Verification failed; automated remediation was not effective for this incident."
        )

        top = ctx.resolution.recommendations[0] if ctx.resolution.recommendations else None
        next_action = (
            f"Hand off to {team} to apply '{top.action}' under {team} ownership, "
            f"then re-verify the service health."
            if top
            else f"Hand off to {team} for manual diagnosis and fix."
        )
        return EscalationResult(
            recommended_team=team,
            reason=reason,
            next_action=next_action,
            escalated=True,
        )

    def run(self, ctx: AnalysisResult) -> AnalysisResult:
        ctx.escalation = self.escalate(ctx)
        return ctx


class EscalationRunner(EscalationAgent):
    def __init__(self, emit=None):
        self._emit = emit

    def run(self, ctx: AnalysisResult) -> AnalysisResult:
        if self._emit:
            self._emit(self.name, EventStatus.RUNNING.value, "Recommending support team", ctx.incident.number)
        ctx = super().run(ctx)
        if self._emit:
            self._emit(
                self.name,
                EventStatus.COMPLETED.value,
                f"Escalated to {ctx.escalation.recommended_team}",
                ctx.escalation.reason,
            )
        return ctx