"""Root Cause Analysis agent.

Derives the most probable root cause from the evidence actually collected for
the selected incident: the parsed log signatures, the retrieved knowledge, and
the incident details. The cause text, supporting evidence and confidence score
are all computed from that data, so different incidents produce different RCs.
"""

from __future__ import annotations

import math

from plm_commander.agents.base import Agent
from plm_commander.models import AnalysisResult, EventStatus, RootCause

# signature -> (cause template, baseline confidence)
# {service} is interpolated from the log evidence; cause text is otherwise a
# template, but the concrete service / module come from the incident data.
_PROFILES: dict[str, tuple[str, float]] = {
    "ENOVIA_CONNECTION_TIMEOUT": (
        "ENOVIA Connector ({service}) connectivity failure / stale connection "
        "pool preventing the connector from reaching the ENOVIA FCS.",
        0.88,
    ),
    "CHECKIN_ABORTED": (
        "Check-in transaction aborted by {service} due to connectivity loss to "
        "ENOVIA during upload.",
        0.80,
    ),
    "SESSION_AUTH": (
        "Authentication failure in {service}: credential mismatch triggered "
        "the account lockout policy for the affected user.",
        0.85,
    ),
    "UPLOAD_FAILED": (
        "Upload storage / temp quota exhausted on the file store used by "
        "{service}.",
        0.84,
    ),
    "LICENSE_UNAVAILABLE": (
        "License server ({service}) unavailable or license pool exhausted; "
        "FLEXlm is not accepting checkouts.",
        0.87,
    ),
    "WORKFLOW_APPROVAL_FAILED": (
        "Workflow routing configuration missing for the approval node managed "
        "by {service}.",
        0.86,
    ),
    "DB_CONNECTION_TIMEOUT": (
        "Database connection pool exhaustion / database load in the ENOVIA "
        "data source accessed through {service}.",
        0.86,
    ),
    "SYNC_FAILED": (
        "Sync target endpoint unreachable or misconfigured firewall for the "
        "job handled by {service}.",
        0.85,
    ),
    "BOM_IMPORT_FAILED": (
        "Invalid BOM data / mapping mismatch in the import performed by "
        "{service}.",
        0.82,
    ),
    "HIGH_CPU_UTILIZATION": (
        "CPU saturation on {service} caused by a runaway synthetic batch workload.",
        0.86,
    ),
    "PLM_SERVICE_UNAVAILABLE": (
        "The PLM application service managed by {service} is unavailable after a failed health check.",
        0.86,
    ),
}


class RootCauseAgent(Agent):
    name = "Root Cause Analysis"

    def analyze(self, ctx: AnalysisResult) -> RootCause:
        inc = ctx.incident
        primary = ctx.log_analysis.primary_error
        top = ctx.knowledge.top

        reasoning = ctx.knowledge.reasoning_context
        if ctx.knowledge.insufficient_evidence:
            evidence = (
                reasoning.supporting_evidence
                if reasoning
                else ["No sufficient knowledge evidence was validated."]
            )
            return RootCause(
                cause="Insufficient evidence for a confident root-cause assessment.",
                confidence=reasoning.confidence if reasoning else 0.45,
                supporting_evidence=evidence,
                explanation=(
                    "Agentic RAG could not validate enough evidence. Manual review "
                    "or escalation is required."
                ),
            )

        # ---- determine signature (from logs, else from incident text) ----
        etype = primary.error_type if primary else self._infer_signature(inc)

        if etype and etype in _PROFILES:
            cause_tmpl, base = _PROFILES[etype]
            service = primary.service if primary else inc.subcategory
            cause = cause_tmpl.format(service=service)
        else:
            cause = (
                f"No single dominant signature for '{inc.title}'; "
                f"manual review required for module {inc.subcategory}."
            )
            base = 0.55

        # --- assemble evidence from the actual data ----------------------
        evidence: list[str] = []
        for ev in ctx.log_analysis.evidence:
            if ev is primary:
                evidence.append(
                    f"Dominant error: {ev.error_type} (count={ev.count}) in service {ev.service}"
                )
            else:
                evidence.append(f"Secondary error: {ev.error_type} (count={ev.count})")
        if not ctx.log_analysis.evidence:
            evidence.append(f"No fault signature matched in the log for {inc.number}")
        monitoring = inc.extended.get("monitoring_diagnostics", {})
        for metric in monitoring.get("metrics", []):
            if metric.get("status") in {"critical", "warning"}:
                evidence.append(
                    f"Monitoring: {metric.get('metric')}={metric.get('value')} "
                    f"{metric.get('unit')} ({metric.get('status')})"
                )

        if ctx.knowledge.hits:
            for hit in ctx.knowledge.hits[:3]:
                evidence.append(
                    f"Knowledge hit: {hit.source_type.value} '{hit.source}' "
                    f"(similarity {hit.similarity:.0%})"
                )
        evidence.append(f"Incident {inc.number} - {inc.title} (priority {inc.priority.value})")
        evidence.append(f"Affected module: {inc.subcategory}")
        if reasoning:
            evidence.append(reasoning.summary)
            evidence.extend(reasoning.supporting_evidence)

        # --- confidence from evidence -------------------------------------
        conf = base
        # reinforce when a relevant knowledge doc corroborates the cause
        corroborated = self._knowledge_corroborates(etype, ctx)
        if corroborated:
            conf += 0.05
        if primary:
            conf += min(0.06, 0.02 * math.log1p(primary.count))
        if not primary:
            conf -= 0.15
        # incident severity jitter
        if inc.priority.value == "P1":
            conf += 0.02
        confidence = round(max(0.5, min(0.97, conf)), 2)

        explanation = (
            "Root cause is inferred by correlating the parsed log signatures, "
            "the retrieved knowledge base entries and the incident metadata "
            "for this specific incident. Confidence combines log evidence "
            "strength, knowledge corroboration and incident severity. "
            f"Reasoning provider: {reasoning.provider}."
            if reasoning
            else "Root cause is inferred from log and incident evidence."
        )
        return RootCause(cause=cause, confidence=confidence, supporting_evidence=evidence, explanation=explanation)

    @staticmethod
    def _infer_signature(incident) -> str:
        text = f"{incident.title} {incident.short_description} {incident.description}".lower()
        if "check in" in text or "check-in" in text:
            return "ENOVIA_CONNECTION_TIMEOUT"
        if "login" in text or "log in" in text or "credential" in text:
            return "SESSION_AUTH"
        if "upload" in text:
            return "UPLOAD_FAILED"
        if "licen" in text:
            return "LICENSE_UNAVAILABLE"
        if "workflow" in text or "approval" in text:
            return "WORKFLOW_APPROVAL_FAILED"
        if "database" in text or "db" in text.split():
            return "DB_CONNECTION_TIMEOUT"
        if "sync" in text:
            return "SYNC_FAILED"
        if "bom" in text.split():
            return "BOM_IMPORT_FAILED"
        if "cpu" in text or "utilization" in text:
            return "HIGH_CPU_UTILIZATION"
        if "service unavailable" in text or "application down" in text:
            return "PLM_SERVICE_UNAVAILABLE"
        return ""

    @staticmethod
    def _knowledge_corroborates(etype: str, ctx: AnalysisResult) -> bool:
        if not etype:
            return False
        keywords = {
            "ENOVIA_CONNECTION_TIMEOUT": ("connector", "connection pool"),
            "CHECKIN_ABORTED": ("check-in", "connector"),
            "SESSION_AUTH": ("password", "lockout", "credential"),
            "UPLOAD_FAILED": ("storage", "quota", "upload"),
            "LICENSE_UNAVAILABLE": ("licen", "lmgrd", "pool"),
            "WORKFLOW_APPROVAL_FAILED": ("routing", "workflow", "approver"),
            "DB_CONNECTION_TIMEOUT": ("pool", "database", "connection"),
            "SYNC_FAILED": ("sync", "endpoint", "firewall"),
            "BOM_IMPORT_FAILED": ("bom", "import", "material"),
            "HIGH_CPU_UTILIZATION": ("cpu", "utilization", "workload"),
            "PLM_SERVICE_UNAVAILABLE": ("service", "unavailable", "health check"),
        }
        kw = keywords.get(etype, ())
        for hit in ctx.knowledge.hits[:5]:
            if hit.similarity >= 0.6:
                blob = (hit.snippet + " " + (hit.resolved_solution or "")).lower()
                if any(k in blob for k in kw):
                    return True
        return False

    def run(self, ctx: AnalysisResult) -> AnalysisResult:
        ctx.root_cause = self.analyze(ctx)
        return ctx


class RootCauseRunner(RootCauseAgent):
    def __init__(self, emit=None):
        self._emit = emit

    def run(self, ctx: AnalysisResult) -> AnalysisResult:
        if self._emit:
            self._emit(self.name, EventStatus.RUNNING.value, "Correlating log + knowledge evidence", ctx.incident.number)
        ctx = super().run(ctx)
        if self._emit:
            self._emit(
                self.name, EventStatus.COMPLETED.value,
                f"Confidence {ctx.root_cause.confidence:.0%}",
                ctx.root_cause.cause,
            )
        return ctx