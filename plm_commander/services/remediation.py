"""Approval-gated mock remediation executor."""

from __future__ import annotations

from plm_commander.agents.automation import AutomationAgent
from plm_commander.agents.log_analysis import LogAnalysisAgent
from plm_commander.agents.resolution import ResolutionAgent
from plm_commander.agents.root_cause import RootCauseAgent
from plm_commander.config import settings
from plm_commander.models import AnalysisResult, RemediationExecution
from plm_commander.rag.knowledge_service import KnowledgeService
from plm_commander.servicenow.mock_service_now import MockServiceNow


class MockRemediationError(RuntimeError):
    """Raised when an approval-gated mock remediation cannot run."""


class MockRemediationExecutor:
    """Executes a selected existing recommendation as a mock action."""

    def __init__(
        self,
        service_now: MockServiceNow,
        knowledge: KnowledgeService | None = None,
    ) -> None:
        self._service_now = service_now
        self._knowledge = knowledge or KnowledgeService()

    def execute(
        self,
        incident_number: str,
        action: str,
        approved: bool,
    ) -> dict:
        if not approved:
            raise MockRemediationError(
                "Remediation requires explicit engineer approval"
            )
        if not settings.automation_enabled:
            raise MockRemediationError(
                "Mock remediation is disabled by PLM_AUTOMATION_ENABLED"
            )

        incident = self._service_now.get_incident(incident_number)
        if incident is None:
            raise MockRemediationError(
                f"Incident {incident_number} not found"
            )

        if incident.extended.get("remediation_failure"):
            failed = RemediationExecution(
                action=action,
                status="failed",
                approved=True,
                mock=True,
                error="Configured mock remediation failure",
            )
            self._service_now.set_remediation_result(incident_number, failed)
            raise MockRemediationError(failed.error)

        ctx = AnalysisResult(incident=incident)
        LogAnalysisAgent().run(ctx)
        # The knowledge repository is shared by the existing RAG agent and MCP
        # server; the executor only needs its evidence-backed recommendations.
        from plm_commander.agents.knowledge_rag import KnowledgeRagAgent

        KnowledgeRagAgent(store=self._knowledge.ensure_store()).run(ctx)
        RootCauseAgent().run(ctx)
        ResolutionAgent().run(ctx)

        selected = next(
            (
                recommendation
                for recommendation in ctx.resolution.recommendations
                if recommendation.action == action
            ),
            None,
        )
        if selected is None:
            raise MockRemediationError(
                f"Action '{action}' is not an allowlisted recommendation"
            )

        ctx.resolution.recommendations = [selected]
        result = AutomationAgent().execute(ctx)
        step = result.steps[0] if result.steps else None
        if step is None:
            raise MockRemediationError(
                f"No mock remediation step was produced for '{action}'"
            )
        result = RemediationExecution(
            action=action,
            status="completed",
            approved=True,
            mock=True,
            step=step.model_dump(mode="json"),
        )
        self._service_now.set_remediation_result(incident_number, result)
        return {
            "incident_number": incident_number,
            "action": action,
            "approved": True,
            "mock": True,
            "step": step.model_dump(mode="json"),
            "remediation": result.model_dump(mode="json"),
        }
