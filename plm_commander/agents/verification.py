"""Incident Verification agent.

Runs AFTER automation. It performs a *simulated* health check against the
affected service and decides whether the incident is resolved or must be
escalated. The outcome is driven by the incident dataset (expected_outcome) so
the demo is deterministic and data-driven: resolved incidents get a PASS and a
clean close, unresolved ones fail the probe and move to escalation.
"""

from __future__ import annotations

from plm_commander.agents.base import Agent
from plm_commander.models import (
    AnalysisResult,
    EventStatus,
    VerificationResult,
)

# error signature -> probe details used in the verification narrative
_PROBE = {
    "ENOVIA_CONNECTION_TIMEOUT": ("ENOVIA Connector", "enovia-ctl health --endpoint fcs-enovia:6080"),
    "CHECKIN_ABORTED": ("ENOVIA Connector", "enovia-ctl health --endpoint fcs-enovia:6080"),
    "SESSION_AUTH": ("Authentication Service", "enovia-ctl auth health"),
    "UPLOAD_FAILED": ("Upload Worker", "enovia-ctl storage check"),
    "LICENSE_UNAVAILABLE": ("License Server (FLEXlm)", "lmstat -a"),
    "WORKFLOW_APPROVAL_FAILED": ("Workflow Engine", "enovia-ctl workflow health"),
    "DB_CONNECTION_TIMEOUT": ("ENOVIA Application Service", "enovia-ctl db check"),
    "SYNC_FAILED": ("Sync Service", "enovia-ctl sync status"),
    "BOM_IMPORT_FAILED": ("BOM Import Service", "enovia-ctl bom validate"),
    "HIGH_CPU_UTILIZATION": ("PLM Worker Pool", "plm-ctl workers health"),
    "PLM_SERVICE_UNAVAILABLE": ("PLM Application Service", "plm-ctl service health"),
}


class VerificationAgent(Agent):
    name = "Incident Verification"

    def verify(self, ctx: AnalysisResult) -> VerificationResult:
        inc = ctx.incident
        failed_step = next(
            (
                step
                for step in ctx.automation.steps
                if step.status == "failed" or not step.result
            ),
            None,
        )
        if failed_step:
            return VerificationResult(
                health_check="FAIL",
                service_status="Down/Degraded",
                incident_status="Pending Escalation",
                resolution_confidence=0.2,
                is_resolved=False,
                detail=(
                    f"Health check FAIL: mock remediation step "
                    f"'{failed_step.name}' failed. "
                    f"{failed_step.detail}"
                ),
            )
        outcome = (inc.expected_outcome or "Resolved").strip().lower()
        resolved = outcome != "escalated"

        primary = ctx.log_analysis.primary_error
        etype = primary.error_type if primary else ""
        service, probe = _PROBE.get(etype, ("Affected service", "health probe"))

        confidence = ctx.root_cause.confidence if (ctx.root_cause and resolved) else 0.0
        confidence = round(max(confidence, 0.5), 2) if resolved else 0.2

        if resolved:
            detail = (
                f"Health check PASS: {probe} reachable. {service} is Running; "
                f"no further '{etype}' errors observed in the logs."
            )
            return VerificationResult(
                health_check="PASS",
                service_status="Running",
                incident_status="Resolved",
                resolution_confidence=confidence,
                is_resolved=True,
                detail=detail,
            )

        detail = (
            f"Health check FAIL: {probe} not reachable. {service} still failing; "
            f"'{etype}' errors remain in the logs after remediation."
        )
        return VerificationResult(
            health_check="FAIL",
            service_status="Down/Degraded",
            incident_status="Pending Escalation",
            resolution_confidence=confidence,
            is_resolved=False,
            detail=detail,
        )

    def run(self, ctx: AnalysisResult) -> AnalysisResult:
        ctx.verification = self.verify(ctx)
        return ctx


class VerificationRunner(VerificationAgent):
    def __init__(self, emit=None):
        self._emit = emit

    def run(self, ctx: AnalysisResult) -> AnalysisResult:
        if self._emit:
            self._emit(self.name, EventStatus.RUNNING.value, "Running health check", ctx.incident.number)
        ctx = super().run(ctx)
        if self._emit:
            msg = (
                "Verified resolved - health check PASS"
                if ctx.verification.is_resolved
                else "Verification FAILED - escalation required"
            )
            self._emit(self.name, EventStatus.COMPLETED.value, msg, ctx.verification.detail)
        return ctx
