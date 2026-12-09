"""Reasoning-provider interface and deterministic offline implementation.

The default provider performs deterministic evidence summarisation. It does
not claim to use a reasoning LLM; real providers can be added later without
changing the agent contract.
"""

from __future__ import annotations

from typing import Protocol

from plm_commander.config import settings
from plm_commander.models import AnalysisResult, ReasoningContext


class ReasoningProvider(Protocol):
    """Contract for evidence-backed reasoning."""

    @property
    def name(self) -> str: ...

    def reason(self, ctx: AnalysisResult) -> ReasoningContext: ...


class DeterministicReasoningProvider:
    """Offline, deterministic evidence summariser."""

    @property
    def name(self) -> str:
        return "deterministic-mock"

    def reason(self, ctx: AnalysisResult) -> ReasoningContext:
        knowledge = ctx.knowledge
        primary = ctx.log_analysis.primary_error
        if knowledge.insufficient_evidence:
            evidence = [
                "No sufficient evidence was validated by Agentic RAG.",
                "The incident requires manual review or escalation.",
            ]
            return ReasoningContext(
                provider=self.name,
                summary="Insufficient evidence for a confident root-cause assessment.",
                supporting_evidence=evidence,
                confidence=0.45,
                insufficient_evidence=True,
                escalation_required=True,
            )

        evidence: list[str] = []
        if primary:
            evidence.append(
                f"Log signature {primary.error_type} occurred {primary.count} time(s)"
            )
        for hit in knowledge.hits[:3]:
            evidence.append(
                f"{hit.source_type.value} {hit.source} validated "
                f"at {hit.similarity:.0%} similarity"
            )

        top = knowledge.top
        confidence = 0.55
        if primary:
            confidence += min(0.15, 0.03 * primary.count)
        if top:
            confidence += min(0.25, top.similarity * 0.25)
        confidence = round(min(0.95, confidence), 2)

        signature = primary.error_type if primary else "unknown"
        summary = (
            f"Deterministic mock reasoning correlated the {signature} log signature "
            f"with {len(knowledge.hits)} validated knowledge evidence item(s)."
        )
        return ReasoningContext(
            provider=self.name,
            summary=summary,
            supporting_evidence=evidence,
            confidence=confidence,
            insufficient_evidence=False,
            escalation_required=False,
        )


def build_reasoning_provider(backend: str | None = None) -> ReasoningProvider:
    """Build the configured reasoning provider.

    Only the deterministic offline provider is implemented today.
    """
    selected = (backend or settings.reasoning_backend).lower()
    if selected == "mock":
        return DeterministicReasoningProvider()
    raise ValueError(f"Unsupported reasoning backend: {selected}")
