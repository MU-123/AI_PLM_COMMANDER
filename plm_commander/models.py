"""Pydantic domain models shared across agents, API and UI.

Kept framework-agnostic (no FastAPI/Streamlit imports) so the core can be
reused from any entry point and swapped behind real integrations later.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

UTC = timezone.utc


def utcnow() -> datetime:
    return datetime.now(UTC)


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------
class Severity(str, Enum):
    P1 = "P1"
    P2 = "P2"
    P3 = "P3"
    P4 = "P4"


class IncidentState(str, Enum):
    NEW = "New"
    IN_PROGRESS = "In Progress"
    ASSESSED = "Assessed"
    RESOLVED = "Resolved"
    CLOSED = "Closed"
    ESCALATED = "Escalated"
    PENDING_ESCALATION = "Pending Escalation"


class AgentName(str, Enum):
    COMMANDER = "Commander"
    INCIDENT_ANALYSIS = "Incident Analysis"
    LOG_ANALYSIS = "Log Analysis"
    KNOWLEDGE_RAG = "Knowledge RAG"
    ROOT_CAUSE = "Root Cause Analysis"
    RESOLUTION = "Resolution Recommendation"
    AUTOMATION = "Automation"
    VERIFICATION = "Incident Verification"
    ESCALATION = "Escalation"
    REPORT = "Report Generation"


class EventStatus(str, Enum):
    STARTED = "started"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class AgentExecutionState(str, Enum):
    IDLE = "idle"
    FETCHING = "fetching"
    ANALYZING = "analyzing"
    RETRIEVING = "retrieving"
    ROOT_CAUSE = "root_cause"
    RESOLUTION = "resolution"
    AWAITING_APPROVAL = "awaiting_approval"
    REMEDIATING = "remediating"
    VERIFYING = "verifying"
    ESCALATING = "escalating"
    REPORTING = "reporting"
    PATCHING = "patching"
    COMPLETED = "completed"
    ESCALATED = "escalated"
    FAILED = "failed"


class ApprovalStatus(str, Enum):
    AWAITING = "awaiting"
    APPROVED = "approved"
    REJECTED = "rejected"


class KnowledgeSourceType(str, Enum):
    RUNBOOK = "runbook"
    SOP = "sop"
    HISTORICAL_TICKET = "historical_ticket"
    TEAMS_HISTORY = "teams_history"
    ENGINEER_NOTES = "engineer_notes"


# ---------------------------------------------------------------------------
# Agentic RAG
# ---------------------------------------------------------------------------
class RetrievalPlan(BaseModel):
    query: str
    source_types: list[KnowledgeSourceType]
    metadata_filters: dict[str, Any] = Field(default_factory=dict)
    attempt: int = 1
    rewritten: bool = False
    rationale: str = ""


class EvidenceEvaluation(BaseModel):
    is_sufficient: bool = False
    relevance_score: float = 0.0
    supporting_evidence: list[str] = Field(default_factory=list)
    reason: str = ""
    insufficient_evidence: bool = False
    escalation_required: bool = False


class RetrievalAttempt(BaseModel):
    attempt: int
    query: str
    source_types: list[KnowledgeSourceType]
    metadata_filters: dict[str, Any] = Field(default_factory=dict)
    hits_before: int = 0
    hits_after: int = 0
    relevant_hits: int = 0
    rewritten: bool = False
    evaluation: EvidenceEvaluation = Field(default_factory=EvidenceEvaluation)


class ReasoningContext(BaseModel):
    provider: str
    summary: str
    supporting_evidence: list[str] = Field(default_factory=list)
    confidence: float = 0.0
    insufficient_evidence: bool = False
    escalation_required: bool = False


class AgentExecutionRecord(BaseModel):
    state: AgentExecutionState
    agent: str
    status: EventStatus
    detail: str = ""
    error: str = ""
    attempts: int = 1
    duration_ms: float = 0.0
    timestamp: datetime = Field(default_factory=utcnow)


# ---------------------------------------------------------------------------
# MCP
# ---------------------------------------------------------------------------
class MCPToolDefinition(BaseModel):
    server: str
    name: str
    description: str = ""
    input_schema: dict[str, Any] = Field(default_factory=dict)


class MCPServerStatus(BaseModel):
    name: str
    status: str = "disconnected"
    tools: list[str] = Field(default_factory=list)
    error: str = ""
    updated_at: datetime = Field(default_factory=utcnow)
    last_successful_connection: datetime | None = None


class MCPToolInvocation(BaseModel):
    server: str
    tool: str
    agent: str = ""
    arguments: dict[str, Any] = Field(default_factory=dict)
    success: bool
    result: Any = None
    error: str = ""
    duration_ms: float = 0.0
    timestamp: datetime = Field(default_factory=utcnow)


class ApprovalDecision(BaseModel):
    status: ApprovalStatus
    selected_action: str = ""
    engineer: str = ""
    reason: str = ""
    timestamp: datetime = Field(default_factory=utcnow)


class RemediationExecution(BaseModel):
    action: str
    status: str = "completed"
    approved: bool = True
    mock: bool = True
    step: dict[str, Any] = Field(default_factory=dict)
    error: str = ""
    timestamp: datetime = Field(default_factory=utcnow)


# ---------------------------------------------------------------------------
# ServiceNow Incident
# ---------------------------------------------------------------------------
class Incident(BaseModel):
    number: str
    title: str
    priority: Severity
    state: IncidentState = IncidentState.NEW
    category: str = "Application"
    subcategory: str = "3DEXPERIENCE"
    short_description: str = ""
    description: str = ""
    impact: str = "High"
    urgency: str = "High"
    assignment_group: str = "PLM Support L1"
    assigned_to: str = "Unassigned"
    caller: str = ""
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    resolved_at: datetime | None = None
    work_notes: list[dict[str, Any]] = Field(default_factory=list)
    ai_analysis: dict[str, Any] | None = None
    extended: dict[str, Any] = Field(default_factory=dict)
    approval: ApprovalDecision | None = None
    remediation: RemediationExecution | None = None
    lifecycle_status: str = "new"
    # --- data-driven dataset references ---------------------------------
    log_file: str = ""
    expected_root_cause: str = ""
    expected_resolutions: list[str] = Field(default_factory=list)
    # --- verification / escalation outcome for the mock workflow --------
    expected_outcome: str = "Resolved"  # "Resolved" | "Escalated"
    escalation_team: str = ""
    escalation_reason: str = ""

    @property
    def age_minutes(self) -> float:
        end = self.resolved_at or utcnow()
        return max(0.0, (end - self.created_at).total_seconds() / 60.0)


# ---------------------------------------------------------------------------
# Agent outputs
# ---------------------------------------------------------------------------
class LogEvidence(BaseModel):
    line: str
    timestamp: str = ""
    level: str = ""
    message: str = ""
    service: str = ""
    error_type: str = ""
    count: int = 1
    matched: bool = True


class LogAnalysisResult(BaseModel):
    total_lines: int = 0
    errors_found: int = 0
    primary_error: LogEvidence | None = None
    evidence: list[LogEvidence] = Field(default_factory=list)
    summary: str = ""


class KnowledgeHit(BaseModel):
    source_type: KnowledgeSourceType
    source: str
    title: str
    snippet: str
    similarity: float = 0.0
    resolved_solution: str | None = None
    incident: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)
    validated: bool = False
    validation_reason: str = ""


class KnowledgeResult(BaseModel):
    query: str = ""
    hits: list[KnowledgeHit] = Field(default_factory=list)
    attempts: list[RetrievalAttempt] = Field(default_factory=list)
    insufficient_evidence: bool = False
    escalation_required: bool = False
    reasoning_context: ReasoningContext | None = None

    @property
    def top(self) -> KnowledgeHit | None:
        return self.hits[0] if self.hits else None


class RootCause(BaseModel):
    cause: str
    confidence: float = 0.0
    supporting_evidence: list[str] = Field(default_factory=list)
    explanation: str = ""


class Recommendation(BaseModel):
    action: str
    confidence: float
    detail: str = ""
    automated: bool = False
    command: str | None = None


class ResolutionResult(BaseModel):
    recommendations: list[Recommendation] = Field(default_factory=list)


class AutomationStep(BaseModel):
    name: str
    status: str
    detail: str
    command: str | None = None
    result: bool = False


class AutomationResult(BaseModel):
    mode: str = "simulated"
    steps: list[AutomationStep] = Field(default_factory=list)


class VerificationResult(BaseModel):
    """Outcome of post-remediation verification (mock health check)."""

    health_check: str = "PASS"  # PASS | FAIL
    service_status: str = "Running"
    incident_status: str = "Resolved"  # Resolved | Pending Escalation
    resolution_confidence: float = 0.0
    is_resolved: bool = True
    detail: str = ""


class EscalationResult(BaseModel):
    recommended_team: str = ""
    reason: str = ""
    next_action: str = ""
    escalated: bool = True


class RcaReport(BaseModel):
    incident_number: str = ""
    title: str = ""
    summary: str = ""
    root_cause: RootCause | None = None
    log_highlights: list[str] = Field(default_factory=list)
    knowledge_references: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)
    automation_performed: list[str] = Field(default_factory=list)
    resolved: bool = True
    escalation_team: str = ""
    escalation_reason: str = ""
    escalation_next_action: str = ""
    escaltion_recommended: bool = False
    generated_at: datetime = Field(default_factory=utcnow)

    def to_markdown(self) -> str:
        lines: list[str] = [
            f"# RCA Report - {self.incident_number}",
            "",
            f"**Title:** {self.title}",
            f"**Generated:** {self.generated_at.isoformat()}",
            "",
            "## Summary",
            self.summary or "_No summary_",
        ]
        if self.root_cause:
            rc = self.root_cause
            lines += [
                "",
                "## Root Cause Analysis",
                f"- **Cause:** {rc.cause}",
                f"- **Confidence:** {rc.confidence * 100:.0f}%",
                "- **Evidence:**",
                *[f"  - {e}" for e in rc.supporting_evidence],
            ]
        if self.log_highlights:
            lines += ["", "## Log Highlights", *[f"- {e}" for e in self.log_highlights]]
        if self.knowledge_references:
            lines += [
                "",
                "## Knowledge References",
                *[f"- {r}" for r in self.knowledge_references],
            ]
        if self.recommendations:
            lines += [
                "",
                "## Recommended Actions",
                *[f"- {r}" for r in self.recommendations],
            ]
        if self.automation_performed:
            lines += [
                "",
                "## Automation Performed",
                *[f"- {a}" for a in self.automation_performed],
            ]
        lines += ["", "## Verification"]
        if self.resolved:
            lines += [
                "- **Result:** Incident Successfully Resolved",
                "- **Health Check:** PASS",
                "- **Service Status:** Running",
            ]
        else:
            lines += [
                "- **Result:** Incident Requires Escalation",
                "- **Health Check:** FAIL",
                "- **Service Status:** Down/Degraded",
                f"- **Recommended Team:** {self.escalation_team or 'n/a'}",
                f"- **Reason:** {self.escalation_reason or 'n/a'}",
                f"- **Next Action:** {self.escalation_next_action or 'n/a'}",
            ]
        return "\n".join(lines)


class AnalysisResult(BaseModel):
    incident: Incident
    incident_analysis: dict[str, Any] = Field(default_factory=dict)
    log_analysis: LogAnalysisResult = Field(default_factory=LogAnalysisResult)
    knowledge: KnowledgeResult = Field(default_factory=KnowledgeResult)
    root_cause: RootCause | None = None
    resolution: ResolutionResult = Field(default_factory=ResolutionResult)
    automation: AutomationResult = Field(default_factory=AutomationResult)
    verification: VerificationResult | None = None
    escalation: EscalationResult | None = None
    report: RcaReport | None = None
    timeline: list[dict[str, Any]] = Field(default_factory=list)
    duration_seconds: float = 0.0
    agent_state: AgentExecutionState = AgentExecutionState.IDLE
    approval_status: str = "not_required"
    approval_decision: str = ""
    approval: ApprovalDecision | None = None
    remediation: RemediationExecution | None = None
    execution_history: list[AgentExecutionRecord] = Field(default_factory=list)
    mcp_statuses: list[MCPServerStatus] = Field(default_factory=list)
    mcp_history: list[MCPToolInvocation] = Field(default_factory=list)