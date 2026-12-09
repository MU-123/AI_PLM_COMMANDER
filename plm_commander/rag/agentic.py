"""Iterative Agentic RAG planning and evidence evaluation."""

from __future__ import annotations

import re
from typing import Protocol

from plm_commander.config import settings
from plm_commander.models import (
    AnalysisResult,
    EvidenceEvaluation,
    KnowledgeHit,
    KnowledgeResult,
    KnowledgeSourceType,
    RetrievalPlan,
)
from plm_commander.reasoning import ReasoningProvider
from plm_commander.signatures import infer_error_signature, is_known_error_signature

_CORE_SOURCE_TYPES = [
    KnowledgeSourceType.RUNBOOK,
    KnowledgeSourceType.SOP,
    KnowledgeSourceType.HISTORICAL_TICKET,
]
_STOP_WORDS = {
    "the",
    "and",
    "for",
    "with",
    "from",
    "this",
    "that",
    "into",
    "user",
    "incident",
}
_WORD_RE = re.compile(r"[a-z0-9]+")


class QueryPlanner(Protocol):
    """Plans and rewrites context-aware knowledge queries."""

    def plan(self, ctx: AnalysisResult) -> RetrievalPlan: ...

    def rewrite(
        self,
        ctx: AnalysisResult,
        plan: RetrievalPlan,
        attempt: int,
        evaluation: EvidenceEvaluation,
    ) -> RetrievalPlan: ...


class RetrievalEvaluator(Protocol):
    """Evaluates retrieved evidence for relevance and sufficiency."""

    def evaluate(
        self,
        ctx: AnalysisResult,
        plan: RetrievalPlan,
        hits: list[KnowledgeHit],
    ) -> EvidenceEvaluation: ...


class DeterministicQueryPlanner:
    """Offline query planner with deterministic source selection."""

    def plan(self, ctx: AnalysisResult) -> RetrievalPlan:
        inc = ctx.incident
        primary = ctx.log_analysis.primary_error
        signature = (
            primary.error_type
            if primary and is_known_error_signature(primary.error_type)
            else infer_error_signature(
                f"{inc.title} {inc.short_description} {inc.description}"
            )
        )
        query = " ".join(
            part
            for part in (
                inc.title,
                inc.category,
                inc.subcategory,
                inc.priority.value,
                inc.short_description,
                inc.description,
                signature,
            )
            if part
        )
        source_types = list(_CORE_SOURCE_TYPES)
        if inc.priority.value in {"P1", "P2"}:
            source_types.append(KnowledgeSourceType.TEAMS_HISTORY)
        if inc.priority.value == "P1":
            source_types.append(KnowledgeSourceType.ENGINEER_NOTES)

        filters = {
            "incident": inc.number,
            "category": inc.category,
            "plm_module": inc.subcategory,
            "priority": inc.priority.value,
            "error_signature": signature,
            "doc_type": {"$in": [s.value for s in source_types]},
        }
        return RetrievalPlan(
            query=query,
            source_types=source_types,
            metadata_filters=filters,
            attempt=1,
            rationale="Context-aware initial query using incident, module, priority and error signature.",
        )

    def rewrite(
        self,
        ctx: AnalysisResult,
        plan: RetrievalPlan,
        attempt: int,
        evaluation: EvidenceEvaluation,
    ) -> RetrievalPlan:
        inc = ctx.incident
        primary = ctx.log_analysis.primary_error
        signature = primary.error_type if primary else ""
        suffix = "root cause resolution" if attempt == 2 else "similar historical incident verified fix"
        query = f"{inc.title} {signature} {suffix} {evaluation.reason}"
        filters = dict(plan.metadata_filters)
        if attempt == 2:
            filters.pop("priority", None)
        elif attempt == 3:
            filters = {
                "incident": inc.number,
                "doc_type": {"$in": [s.value for s in plan.source_types]},
            }
        return RetrievalPlan(
            query=query,
            source_types=plan.source_types,
            metadata_filters=filters,
            attempt=attempt,
            rewritten=True,
            rationale=f"Rewritten after insufficient evidence: {evaluation.reason}",
        )


class DeterministicRetrievalEvaluator:
    """Offline relevance evaluator using metadata, similarity and lexical overlap."""

    def evaluate(
        self,
        ctx: AnalysisResult,
        plan: RetrievalPlan,
        hits: list[KnowledgeHit],
    ) -> EvidenceEvaluation:
        query_terms = self._terms(plan.query)
        relevant: list[KnowledgeHit] = []
        supporting: list[str] = []

        for hit in hits:
            if hit.source_type not in plan.source_types:
                continue
            if not self._metadata_matches(hit, plan.metadata_filters):
                continue
            overlap = self._lexical_overlap(query_terms, hit.snippet)
            score = max(hit.similarity, overlap)
            if score < settings.knowledge_similarity_threshold and overlap < 0.25:
                continue
            hit.validated = True
            hit.validation_reason = (
                f"metadata matched; semantic={hit.similarity:.0%}; lexical={overlap:.0%}"
            )
            relevant.append(hit)
            supporting.append(
                f"{hit.source_type.value} {hit.source} - "
                f"{hit.title} (similarity {hit.similarity:.0%})"
            )

        relevant.sort(key=lambda h: h.similarity, reverse=True)
        sufficient = len(relevant) >= 2 and (
            relevant[0].similarity >= settings.knowledge_similarity_threshold
            or self._lexical_overlap(query_terms, relevant[0].snippet) >= 0.25
        )
        reason = (
            "Validated evidence is sufficient."
            if sufficient
            else f"Only {len(relevant)} relevant evidence item(s) were validated."
        )
        return EvidenceEvaluation(
            is_sufficient=sufficient,
            relevance_score=max((h.similarity for h in relevant), default=0.0),
            supporting_evidence=supporting,
            reason=reason,
            insufficient_evidence=not sufficient,
            escalation_required=not sufficient,
        )

    @staticmethod
    def _terms(text: str) -> set[str]:
        return {
            term
            for term in _WORD_RE.findall(text.lower())
            if len(term) > 2 and term not in _STOP_WORDS
        }

    @staticmethod
    def _lexical_overlap(query_terms: set[str], text: str) -> float:
        if not query_terms:
            return 0.0
        text_terms = set(_WORD_RE.findall(text.lower()))
        return len(query_terms & text_terms) / len(query_terms)

    @staticmethod
    def _metadata_matches(hit: KnowledgeHit, filters: dict) -> bool:
        for key, expected in filters.items():
            if key == "doc_type":
                values = expected.get("$in", []) if isinstance(expected, dict) else [expected]
                if hit.source_type.value not in values:
                    return False
            elif hit.metadata.get(key) != expected:
                return False
        return True


def dedupe_hits(hits: list[KnowledgeHit]) -> list[KnowledgeHit]:
    """Remove duplicate evidence by source, title and snippet."""
    unique: list[KnowledgeHit] = []
    seen: set[tuple[str, str, str, str]] = set()
    for hit in hits:
        key = (
            hit.source_type.value,
            hit.source,
            hit.title,
            hit.snippet,
        )
        if key in seen:
            continue
        seen.add(key)
        unique.append(hit)
    return unique


def execute_agentic_rag(
    ctx: AnalysisResult,
    retrieve,
    to_hits,
    planner: QueryPlanner,
    evaluator: RetrievalEvaluator,
    reasoning: ReasoningProvider,
) -> KnowledgeResult:
    """Execute the bounded Agentic RAG loop with a synchronous retriever."""
    plan = planner.plan(ctx)
    result = KnowledgeResult(query=plan.query)
    evaluation = None

    for attempt_number in range(1, 4):
        raw_hits = retrieve(
            plan.query,
            top_k=12,
            where=plan.metadata_filters,
        )
        candidates = dedupe_hits(to_hits(raw_hits))
        evaluation = evaluator.evaluate(ctx, plan, candidates)
        relevant = [hit for hit in candidates if hit.validated]
        result.hits = relevant
        result.attempts.append(
            _attempt(
                attempt_number,
                plan,
                raw_hits,
                candidates,
                relevant,
                evaluation,
            )
        )
        if evaluation.is_sufficient:
            break
        if attempt_number < 3:
            plan = planner.rewrite(ctx, plan, attempt_number + 1, evaluation)

    result.query = plan.query
    result.insufficient_evidence = bool(
        evaluation and evaluation.insufficient_evidence
    )
    result.escalation_required = bool(
        evaluation and evaluation.escalation_required
    )
    ctx.knowledge = result
    result.reasoning_context = reasoning.reason(ctx)
    return result


async def execute_agentic_rag_async(
    ctx: AnalysisResult,
    retrieve,
    to_hits,
    planner: QueryPlanner,
    evaluator: RetrievalEvaluator,
    reasoning: ReasoningProvider,
) -> KnowledgeResult:
    """Execute the bounded Agentic RAG loop with an async retriever."""
    plan = planner.plan(ctx)
    result = KnowledgeResult(query=plan.query)
    evaluation = None

    for attempt_number in range(1, 4):
        raw_hits = await retrieve(
            plan.query,
            top_k=12,
            where=plan.metadata_filters,
        )
        candidates = dedupe_hits(to_hits(raw_hits))
        evaluation = evaluator.evaluate(ctx, plan, candidates)
        relevant = [hit for hit in candidates if hit.validated]
        result.hits = relevant
        result.attempts.append(
            _attempt(
                attempt_number,
                plan,
                raw_hits,
                candidates,
                relevant,
                evaluation,
            )
        )
        if evaluation.is_sufficient:
            break
        if attempt_number < 3:
            plan = planner.rewrite(ctx, plan, attempt_number + 1, evaluation)

    result.query = plan.query
    result.insufficient_evidence = bool(
        evaluation and evaluation.insufficient_evidence
    )
    result.escalation_required = bool(
        evaluation and evaluation.escalation_required
    )
    ctx.knowledge = result
    result.reasoning_context = reasoning.reason(ctx)
    return result


def _attempt(
    attempt_number: int,
    plan: RetrievalPlan,
    raw_hits: list,
    candidates: list[KnowledgeHit],
    relevant: list[KnowledgeHit],
    evaluation: EvidenceEvaluation,
):
    from plm_commander.models import RetrievalAttempt

    return RetrievalAttempt(
        attempt=attempt_number,
        query=plan.query,
        source_types=plan.source_types,
        metadata_filters=plan.metadata_filters,
        hits_before=len(raw_hits),
        hits_after=len(candidates),
        relevant_hits=len(relevant),
        rewritten=plan.rewritten,
        evaluation=evaluation,
    )
