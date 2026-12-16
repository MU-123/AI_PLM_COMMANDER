"""Resolution Recommendation agent.

Generates ranked remediation recommendations grounded in the evidence for the
selected incident: the dominant error signature from the logs, the retrieved
knowledge, and the incident metadata. Confidence per action is adjusted by
knowledge corroboration and log evidence strength, so different incidents
yield different ranked fix lists.
"""

from __future__ import annotations

import math

from plm_commander.agents.base import Agent
from plm_commander.agents.root_cause import RootCauseAgent
from plm_commander.models import AnalysisResult, EventStatus, Recommendation, ResolutionResult

# signature -> candidate actions (data-driven templates; confidence is dynamic)
_ACTIONS: dict[str, list[dict]] = {
    "ENOVIA_CONNECTION_TIMEOUT": [
        {"action": "Restart ENOVIA Connector service", "base": 0.90, "automated": True,
         "command": "systemctl restart enovia-connector",
         "detail": "Resets the stale connection pool to ENOVIA FCS.", "kw": ["connector", "restart"]},
        {"action": "Clear connector local cache", "base": 0.84, "automated": False,
         "command": "enovia-ctl cache clear --service enovia-connector",
         "detail": "Removes corrupted session state; restart the CATIA client after.", "kw": ["cache", "connector"]},
        {"action": "Verify database connectivity to ENOVIA data source", "base": 0.78, "automated": False,
         "command": "enovia-ctl db check", "detail": "Confirms the persistence layer is reachable.", "kw": ["database"]},
    ],
    "CHECKIN_ABORTED": [
        {"action": "Restart ENOVIA Connector service", "base": 0.88, "automated": True,
         "command": "systemctl restart enovia-connector",
         "detail": "Recovers connectivity lost during the aborted check-in.", "kw": ["connector", "restart"]},
        {"action": "Retry the check-in after connectivity restored", "base": 0.82, "automated": False,
         "command": "enovia-ctl checkin retry", "detail": "Resume the failed upload once ENOVIA is reachable.", "kw": ["check-in", "retry"]},
    ],
    "SESSION_AUTH": [
        {"action": "Reset password and unlock the user account", "base": 0.90, "automated": False,
         "command": "enovia-ctl auth reset --user <user>", "detail": "Clears the lockout and restores access.", "kw": ["password", "unlock", "reset"]},
        {"action": "Verify SSO/IdP configuration for the user", "base": 0.82, "automated": False,
         "command": "enovia-ctl auth sso-check --user <user>", "detail": "Confirms attribute mapping with the identity provider.", "kw": ["sso", "idp"]},
        {"action": "Restart the authentication service", "base": 0.76, "automated": True,
         "command": "systemctl restart auth-service",
         "detail": "Use if the lockout is widespread across users.", "kw": ["auth", "restart"]},
    ],
    "UPLOAD_FAILED": [
        {"action": "Check and free storage / temp disk space", "base": 0.90, "automated": False,
         "command": "df -h && enovia-ctl vault check",
         "detail": "Raises the failing storage or temp quota.", "kw": ["storage", "quota", "space"]},
        {"action": "Restart the upload worker service", "base": 0.82, "automated": True,
         "command": "systemctl restart upload-worker",
         "detail": "Resets the upload worker after a failed transfer.", "kw": ["upload", "restart"]},
        {"action": "Clear upload cache and retry the transfer", "base": 0.78, "automated": False,
         "command": "enovia-ctl upload clear-cache", "detail": "Removes partial transfer state.", "kw": ["cache", "upload"]},
    ],
    "LICENSE_UNAVAILABLE": [
        {"action": "Restart the license server service", "base": 0.90, "automated": True,
         "command": "systemctl restart lmgrd",
         "detail": "Recovers the FLEXlm license server and vendor daemon.", "kw": ["lmgrd", "license", "restart"]},
        {"action": "Verify available license count in the pool", "base": 0.84, "automated": False,
         "command": "lmstat -a", "detail": "Confirms licenses are not exhausted.", "kw": ["pool", "license", "lmstat"]},
        {"action": "Check network reachability to the license server", "base": 0.78, "automated": False,
         "command": "netstat -an | findstr 27000", "detail": "Verifies the license port is reachable.", "kw": ["network", "27000"]},
    ],
    "WORKFLOW_APPROVAL_FAILED": [
        {"action": "Verify workflow routing configuration for the node", "base": 0.88, "automated": False,
         "command": "enovia-ctl workflow inspect --node Reviewer",
         "detail": "Identifies the missing routing rule for the approval node.", "kw": ["routing", "workflow", "approver"]},
        {"action": "Restart the workflow engine service", "base": 0.82, "automated": True,
         "command": "systemctl restart workflow-engine",
         "detail": "Reloads the workflow definitions.", "kw": ["workflow", "restart"]},
        {"action": "Re-assign the approver and retry the task", "base": 0.76, "automated": False,
         "command": "enovia-ctl workflow reassign --task <id>", "detail": "Advances the stuck approval.", "kw": ["approver", "reassign"]},
    ],
    "DB_CONNECTION_TIMEOUT": [
        {"action": "Verify database connectivity and load", "base": 0.88, "automated": False,
         "command": "enovia-ctl db check", "detail": "Confirms the database is reachable and healthy.", "kw": ["database", "connectivity"]},
        {"action": "Increase the database connection pool size", "base": 0.84, "automated": False,
         "command": "enovia-ctl db pool --max <n>", "detail": "Alleviates pool exhaustion.", "kw": ["pool", "database"]},
        {"action": "Restart the ENOVIA application service to reset the pool", "base": 0.80, "automated": True,
         "command": "systemctl restart enovia-app", "detail": "Resets the exhausted connection pool.", "kw": ["restart", "pool"]},
    ],
    "SYNC_FAILED": [
        {"action": "Restart the failed sync job", "base": 0.88, "automated": True,
         "command": "enovia-ctl sync run --job SYNC-xxx",
         "detail": "Re-runs the aborted synchronization job.", "kw": ["sync", "job", "restart"]},
        {"action": "Verify source and target endpoint reachability", "base": 0.84, "automated": False,
         "command": "ping eng-mfg-sync", "detail": "Confirms both sync endpoints are reachable.", "kw": ["endpoint", "reachability"]},
        {"action": "Check firewall rules for the sync service", "base": 0.80, "automated": False,
         "command": "enovia-ctl firewall check --service sync", "detail": "Validates the sync ports are open.", "kw": ["firewall", "sync"]},
    ],
    "BOM_IMPORT_FAILED": [
        {"action": "Correct the offending row in the source data", "base": 0.88, "automated": False,
         "command": "python bom_fix.py --row 144", "detail": "Fixes the invalid material reference.", "kw": ["material", "row", "bom"]},
        {"action": "Check BOM import mapping configuration", "base": 0.82, "automated": False,
         "command": "enovia-ctl bom mapping-check", "detail": "Validates the column mapping for the import.", "kw": ["mapping", "bom"]},
        {"action": "Re-run the import after data correction", "base": 0.80, "automated": False,
         "command": "enovia-ctl bom import --file <file>", "detail": "Executes the corrected import.", "kw": ["import", "bom"]},
    ],
    "HIGH_CPU_UTILIZATION": [
        {"action": "Stop the runaway PLM batch workload", "base": 0.90, "automated": True,
         "command": "plm-ctl jobs stop --runaway",
         "detail": "Stops the deterministic CPU-intensive synthetic job.", "kw": ["cpu", "batch", "workload"]},
        {"action": "Review PLM worker capacity and job schedule", "base": 0.82, "automated": False,
         "command": "plm-ctl workers inspect",
         "detail": "Checks worker capacity and schedule contention.", "kw": ["worker", "capacity"]},
    ],
    "PLM_SERVICE_UNAVAILABLE": [
        {"action": "Collect service diagnostics and escalate to PLM Operations", "base": 0.90, "automated": False,
         "command": "plm-ctl service diagnostics",
         "detail": "Collects diagnostics for the shared service outage.", "kw": ["service", "diagnostics"]},
        {"action": "Verify the upstream application dependency", "base": 0.82, "automated": False,
         "command": "plm-ctl dependency health",
         "detail": "Checks dependent services before any restart.", "kw": ["dependency", "health"]},
    ],
}


class ResolutionAgent(Agent):
    name = "Resolution Recommendation"

    def recommend(self, ctx: AnalysisResult) -> ResolutionResult:
        primary = ctx.log_analysis.primary_error
        etype = primary.error_type if primary else RootCauseAgent._infer_signature(ctx.incident)
        candidates = _ACTIONS.get(etype, [])

        recs: list[Recommendation] = []
        for i, cand in enumerate(candidates):
            conf = cand["base"]
            # reinforce by log evidence strength on the primary action
            if primary and i == 0:
                conf += min(0.06, 0.02 * math.log1p(primary.count))
            # reinforce when knowledge corroborates this action
            if self._knowledge_agrees(cand["kw"], ctx):
                conf += 0.04
            if ctx.root_cause and primary:
                pass  # root cause already captured; no extra weight needed
            recs.append(
                Recommendation(
                    action=cand["action"],
                    confidence=round(max(0.5, min(0.98, conf)), 2),
                    detail=cand["detail"],
                    automated=cand.get("automated", False),
                    command=cand.get("command"),
                )
            )

        # add a knowledge-driven recommendation when a matching historical
        # resolution was retrieved and is not already covered
        if not recs:
            for hit in ctx.knowledge.hits:
                if hit.resolved_solution and hit.similarity >= 0.55:
                    recs.append(
                        Recommendation(
                            action=hit.resolved_solution.capitalize(),
                            confidence=round(min(0.95, hit.similarity + 0.1), 2),
                            detail=f"From knowledge: {hit.source_type.value} {hit.source}",
                            automated=False,
                        )
                    )
                    if len(recs) >= 3:
                        break

        recs.sort(key=lambda r: r.confidence, reverse=True)
        return ResolutionResult(recommendations=recs)

    @staticmethod
    def _knowledge_agrees(keywords: list[str], ctx: AnalysisResult) -> bool:
        for hit in ctx.knowledge.hits[:5]:
            blob = (hit.snippet + " " + (hit.resolved_solution or "")).lower()
            if any(k.lower() in blob for k in keywords):
                return True
        return False

    def run(self, ctx: AnalysisResult) -> AnalysisResult:
        ctx.resolution = self.recommend(ctx)
        return ctx


class ResolutionRunner(ResolutionAgent):
    def __init__(self, emit=None):
        self._emit = emit

    def run(self, ctx: AnalysisResult) -> AnalysisResult:
        if self._emit:
            self._emit(self.name, EventStatus.RUNNING.value, "Ranking remediation options", ctx.incident.number)
        ctx = super().run(ctx)
        if self._emit:
            top = ctx.resolution.recommendations[0] if ctx.resolution.recommendations else None
            msg = f"top: {top.action} @{top.confidence:.0%}" if top else "no recommendations"
            self._emit(self.name, EventStatus.COMPLETED.value, msg, "Ranked fix list generated")
        return ctx