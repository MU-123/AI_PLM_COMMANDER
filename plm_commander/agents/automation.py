"""Automation agent (mock).

Performs *simulated* remediation based on the actual recommendations produced
for the selected incident: the automated actions are "executed" (status
completed) with their real commands, and a health-check step is derived from
the incident's error signature. When automation is disabled it only relays the
commands. It never executes against any real system.
"""

from __future__ import annotations

from plm_commander.agents.base import Agent
from plm_commander.config import settings
from plm_commander.models import AnalysisResult, AutomationResult, AutomationStep, EventStatus

_HEALTH_CHECK: dict[str, dict] = {
    "ENOVIA_CONNECTION_TIMEOUT": {"cmd": "enovia-ctl health --endpoint fcs-enovia:6080", "detail": "Probe ENOVIA FCS endpoint after restart."},
    "CHECKIN_ABORTED": {"cmd": "enovia-ctl health --endpoint fcs-enovia:6080", "detail": "Probe ENOVIA reachability."},
    "SESSION_AUTH": {"cmd": "enovia-ctl auth health", "detail": "Verify authentication service health."},
    "UPLOAD_FAILED": {"cmd": "enovia-ctl storage check", "detail": "Verify upload storage capacity."},
    "LICENSE_UNAVAILABLE": {"cmd": "lmstat -a", "detail": "Verify license pool and server status."},
    "WORKFLOW_APPROVAL_FAILED": {"cmd": "enovia-ctl workflow health", "detail": "Verify workflow engine health."},
    "DB_CONNECTION_TIMEOUT": {"cmd": "enovia-ctl db check", "detail": "Verify database connectivity."},
    "SYNC_FAILED": {"cmd": "enovia-ctl sync status", "detail": "Verify sync endpoints and last run."},
    "BOM_IMPORT_FAILED": {"cmd": "enovia-ctl bom validate", "detail": "Validate BOM import data."},
    "HIGH_CPU_UTILIZATION": {"cmd": "plm-ctl workers health", "detail": "Verify worker utilization after stopping the synthetic workload."},
    "PLM_SERVICE_UNAVAILABLE": {"cmd": "plm-ctl service health", "detail": "Verify the synthetic PLM application service."},
}


class AutomationAgent(Agent):
    name = "Automation"

    def execute(self, ctx: AnalysisResult) -> AutomationResult:
        automated = settings.automation_enabled
        steps: list[AutomationStep] = []
        signature = ctx.log_analysis.primary_error.error_type if ctx.log_analysis.primary_error else ""

        # automatable recommendations become simulated/commanded steps
        auto_recs = [r for r in ctx.resolution.recommendations if r.automated and r.command][:2]
        for rec in auto_recs:
            steps.append(
                AutomationStep(
                    name=rec.action,
                    command=rec.command,
                    status="completed" if automated else "proposed",
                    detail=(
                        f"Simulated action applied: {rec.action}."
                        if automated
                        else f"Command provided for engineer to run (automation disabled): {rec.action}."
                    ),
                    result=automated,
                )
            )

        # verification / health check derived from the incident's signature
        health = _HEALTH_CHECK.get(etype := (ctx.log_analysis.primary_error.error_type if ctx.log_analysis.primary_error else ""), {})
        if health:
            steps.append(
                AutomationStep(
                    name=f"Health check: {etype.replace('_', ' ').title()}",
                    command=health["cmd"],
                    status="completed" if automated else "proposed",
                    detail=(
                        f"Simulated health probe passed: {health['detail']}."
                        if automated
                        else f"Health command provided: {health['detail']}"
                    ),
                    result=automated,
                )
            )

        # ensure at least one step exists so the panel is meaningful
        if not steps:
            steps.append(
                AutomationStep(
                    name="Review recommended actions",
                    status="completed",
                    detail="No automated steps; see ranked recommendations for manual remediation.",
                    result=True,
                )
            )

        mode = "simulated" if automated else "manual_commands"
        return AutomationResult(mode=mode, steps=steps)

    def run(self, ctx: AnalysisResult) -> AnalysisResult:
        ctx.automation = self.execute(ctx)
        return ctx


class AutomationRunner(AutomationAgent):
    def __init__(self, emit=None):
        self._emit = emit

    def run(self, ctx: AnalysisResult) -> AnalysisResult:
        if self._emit:
            mode = "simulated" if settings.automation_enabled else "manual"
            self._emit(self.name, EventStatus.RUNNING.value, f"Remediation ({mode})", ctx.incident.number)
        ctx = super().run(ctx)
        if self._emit:
            done = [s for s in ctx.automation.steps if s.result]
            self._emit(
                self.name,
                EventStatus.COMPLETED.value,
                f"{len(done)}/{len(ctx.automation.steps)} steps",
                ctx.automation.mode,
            )
        return ctx