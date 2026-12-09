"""Agentic RAG workflow tests."""

from __future__ import annotations

from plm_commander.agents.knowledge_rag import KnowledgeRagAgent
from plm_commander.agents.root_cause import RootCauseAgent
from plm_commander.models import (
    AnalysisResult,
    Incident,
    LogAnalysisResult,
    LogEvidence,
    Severity,
)
from plm_commander.rag.agentic import DeterministicQueryPlanner
from plm_commander.rag.loader import build_chunks


class EmptyStore:
    def query(self, text, top_k=None, where=None):
        return []


class IrrelevantStore:
    def query(self, text, top_k=None, where=None):
        return [
            {
                "text": "Completely unrelated banana recipe.",
                "metadata": {
                    "incident": "INC999",
                    "category": "Application",
                    "plm_module": "3DEXPERIENCE",
                    "priority": "P2",
                    "error_signature": "ENOVIA_CONNECTION_TIMEOUT",
                    "doc_type": "runbook",
                    "source": "runbook.md",
                    "doc_title": "Unrelated",
                },
                "distance": 0.9,
            }
        ]


class DuplicateStore:
    def query(self, text, top_k=None, where=None):
        payload = {
            "text": "Restart the ENOVIA connector to clear the stale connection pool.",
            "metadata": {
                "incident": "INC999",
                "category": "Application",
                "plm_module": "3DEXPERIENCE",
                "priority": "P2",
                "error_signature": "ENOVIA_CONNECTION_TIMEOUT",
                "doc_type": "runbook",
                "source": "runbook.md",
                "doc_title": "ENOVIA runbook",
            },
            "distance": 0.2,
        }
        return [payload, dict(payload)]


def _ctx(number: str = "INC999") -> AnalysisResult:
    incident = Incident(
        number=number,
        title="CATIA check-in failed",
        priority=Severity.P2,
        category="Application",
        subcategory="3DEXPERIENCE",
        short_description="CATIA model cannot be checked in.",
        description="Connection timeout while accessing ENOVIA.",
    )
    return AnalysisResult(
        incident=incident,
        log_analysis=LogAnalysisResult(
            primary_error=LogEvidence(
                line="x",
                error_type="ENOVIA_CONNECTION_TIMEOUT",
                count=3,
            )
        ),
    )


def test_agentic_rag_validates_sources_and_records_attempts(seeded_service_now, vector_store):
    ctx = _ctx("INC0012345")
    ctx.incident = seeded_service_now.get_incident("INC0012345")

    KnowledgeRagAgent(store=vector_store).run(ctx)

    assert ctx.knowledge.hits
    assert all(hit.validated for hit in ctx.knowledge.hits)
    assert all(hit.metadata["incident"] == "INC0012345" for hit in ctx.knowledge.hits)
    assert ctx.knowledge.attempts
    assert ctx.knowledge.attempts[0].evaluation.supporting_evidence
    assert ctx.knowledge.reasoning_context is not None
    assert ctx.knowledge.reasoning_context.provider == "deterministic-mock"
    assert ctx.knowledge.insufficient_evidence is False
    assert ctx.knowledge.escalation_required is False
    assert ctx.knowledge.model_dump(mode="json")["attempts"]


def test_agentic_rag_missing_evidence_rewrites_three_times():
    ctx = _ctx()

    KnowledgeRagAgent(store=EmptyStore()).run(ctx)

    assert len(ctx.knowledge.attempts) == 3
    assert [attempt.attempt for attempt in ctx.knowledge.attempts] == [1, 2, 3]
    assert ctx.knowledge.attempts[0].rewritten is False
    assert ctx.knowledge.attempts[1].rewritten is True
    assert ctx.knowledge.attempts[2].rewritten is True
    assert len({attempt.query for attempt in ctx.knowledge.attempts}) == 3
    assert ctx.knowledge.insufficient_evidence is True
    assert ctx.knowledge.escalation_required is True
    assert ctx.knowledge.reasoning_context is not None
    assert ctx.knowledge.reasoning_context.insufficient_evidence is True


def test_agentic_rag_filters_irrelevant_knowledge():
    ctx = _ctx()

    KnowledgeRagAgent(store=IrrelevantStore()).run(ctx)

    assert ctx.knowledge.hits == []
    assert all(attempt.relevant_hits == 0 for attempt in ctx.knowledge.attempts)
    assert ctx.knowledge.insufficient_evidence is True


def test_agentic_rag_deduplicates_evidence():
    ctx = _ctx()

    KnowledgeRagAgent(store=DuplicateStore()).run(ctx)

    assert len(ctx.knowledge.hits) == 1
    assert ctx.knowledge.attempts[0].hits_before == 2
    assert ctx.knowledge.attempts[0].hits_after == 1


def test_insufficient_evidence_produces_explicit_root_cause():
    ctx = _ctx()
    KnowledgeRagAgent(store=EmptyStore()).run(ctx)

    RootCauseAgent().run(ctx)

    assert ctx.root_cause is not None
    assert "Insufficient evidence" in ctx.root_cause.cause
    assert ctx.root_cause.confidence <= 0.45
    assert "Manual review" in ctx.root_cause.explanation


def test_query_plan_selects_sources_and_filters_metadata():
    ctx = _ctx()
    plan = DeterministicQueryPlanner().plan(ctx)

    assert "runbook" in [source.value for source in plan.source_types]
    assert "sop" in [source.value for source in plan.source_types]
    assert "historical_ticket" in [source.value for source in plan.source_types]
    assert "teams_history" in [source.value for source in plan.source_types]
    assert plan.metadata_filters["category"] == "Application"
    assert plan.metadata_filters["plm_module"] == "3DEXPERIENCE"
    assert plan.metadata_filters["priority"] == "P2"
    assert plan.metadata_filters["error_signature"] == "ENOVIA_CONNECTION_TIMEOUT"


def test_index_metadata_contains_incident_filters():
    chunks = build_chunks()
    chunk = next(c for c in chunks if c["metadata"]["incident"] == "INC0012345")

    assert chunk["metadata"]["category"] == "Application"
    assert chunk["metadata"]["plm_module"] == "3DEXPERIENCE"
    assert chunk["metadata"]["priority"] == "P1"
    assert chunk["metadata"]["error_signature"] == "ENOVIA_CONNECTION_TIMEOUT"
