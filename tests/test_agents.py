"""Unit tests for individual agents."""

from plm_commander.agents.automation import AutomationAgent
from plm_commander.agents.incident_analysis import IncidentAnalysisAgent
from plm_commander.agents.knowledge_rag import KnowledgeRagAgent
from plm_commander.agents.log_analysis import LogAnalysisAgent
from plm_commander.agents.report import ReportAgent
from plm_commander.agents.resolution import ResolutionAgent
from plm_commander.agents.root_cause import RootCauseAgent
from plm_commander.models import (
    AnalysisResult,
    Incident,
    LogAnalysisResult,
    LogEvidence,
    Severity,
)


def make_ctx(incident, service_now=None) -> AnalysisResult:
    return AnalysisResult(incident=incident)


def test_incident_analysis(seeded_service_now):
    inc = seeded_service_now.get_incident("INC0012345")
    ctx = make_ctx(inc)
    IncidentAnalysisAgent().run(ctx)
    apps = ctx.incident_analysis["affected_applications"]
    assert "ENOVIA" in apps
    assert ctx.incident_analysis["severity"] == "P1"


def test_log_analysis_agent(seeded_service_now):
    inc = seeded_service_now.get_incident("INC0012345")
    ctx = make_ctx(inc)

    agent = LogAnalysisAgent()
    agent.run(ctx)
    assert ctx.log_analysis.primary_error.error_type == "ENOVIA_CONNECTION_TIMEOUT"
    assert ctx.log_analysis.primary_error.service == "ENOVIAConnector"


def test_knowledge_rag(seeded_service_now, vector_store):
    inc = seeded_service_now.get_incident("INC0012345")
    ctx = make_ctx(inc)
    ctx.log_analysis = LogAnalysisResult(
        primary_error=LogEvidence(line="x", error_type="ENOVIA_CONNECTION_TIMEOUT", count=3)
    )
    KnowledgeRagAgent(store=vector_store).run(ctx)
    assert ctx.knowledge.hits
    assert ctx.knowledge.top.similarity >= 0.0


def test_root_cause(seeded_service_now, vector_store):
    inc = seeded_service_now.get_incident("INC0012345")
    ctx = make_ctx(inc)
    ctx.log_analysis = LogAnalysisResult(
        primary_error=LogEvidence(line="x", error_type="ENOVIA_CONNECTION_TIMEOUT", count=5)
    )
    KnowledgeRagAgent(store=vector_store).run(ctx)
    RootCauseAgent().run(ctx)
    assert ctx.root_cause is not None
    assert ctx.root_cause.confidence > 0.8
    assert "ENOVIA" in ctx.root_cause.cause


def test_resolution_ranked(seeded_service_now, vector_store):
    inc = seeded_service_now.get_incident("INC0012345")
    ctx = make_ctx(inc)
    ctx.log_analysis = LogAnalysisResult(
        primary_error=LogEvidence(line="x", error_type="ENOVIA_CONNECTION_TIMEOUT", count=5)
    )
    KnowledgeRagAgent(store=vector_store).run(ctx)
    RootCauseAgent().run(ctx)
    ResolutionAgent().run(ctx)
    recs = ctx.resolution.recommendations
    assert recs
    assert recs[0].confidence >= recs[1].confidence >= recs[2].confidence
    assert "Restart ENOVIA Connector" in recs[0].action.lower() or "connector" in recs[0].action.lower()


def test_automation_simulated(seeded_service_now, vector_store):
    inc = seeded_service_now.get_incident("INC0012345")
    ctx = make_ctx(inc)
    ctx.log_analysis = LogAnalysisResult(
        primary_error=LogEvidence(line="x", error_type="ENOVIA_CONNECTION_TIMEOUT", count=5)
    )
    KnowledgeRagAgent(store=vector_store).run(ctx)
    RootCauseAgent().run(ctx)
    ResolutionAgent().run(ctx)
    AutomationAgent().run(ctx)
    assert ctx.automation.steps
    assert ctx.automation.mode == "simulated"
    assert "Restart ENOVIA Connector" in ctx.automation.steps[0].name


def test_report_generation(seeded_service_now, vector_store):
    inc = seeded_service_now.get_incident("INC0012345")
    ctx = make_ctx(inc)
    ctx.log_analysis = LogAnalysisResult(
        primary_error=LogEvidence(line="x", error_type="ENOVIA_CONNECTION_TIMEOUT", count=5)
    )
    KnowledgeRagAgent(store=vector_store).run(ctx)
    RootCauseAgent().run(ctx)
    ResolutionAgent().run(ctx)
    AutomationAgent().run(ctx)
    ReportAgent().run(ctx)
    md = ctx.report.to_markdown()
    assert ctx.incident.number in md
    assert "Root Cause Analysis" in md
    assert "90%" in md or "95%" in md or "Recommend" in md