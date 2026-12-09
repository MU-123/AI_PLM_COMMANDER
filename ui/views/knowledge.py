"""Knowledge Retrieval (RAG) view.

Displays only documents that were actually retrieved for the active incident
from the per-incident knowledge base. Each hit shows its real title, similarity
score, source and the retrieved text chunk - nothing is generated. When no
relevant document exists (or historical similarity is too low) the UI says so
explicitly instead of showing generic text.
"""

from __future__ import annotations

from collections import defaultdict

import streamlit as st

from plm_commander.config import settings
from plm_commander.models import KnowledgeHit, KnowledgeResult
from ui.common import active_result, render_header

_SOURCE_COLORS = {
    "runbook": "acc",
    "sop": "ok",
    "historical_ticket": "warn",
    "teams_history": "err",
    "engineer_notes": "acc",
}

_LABELS = {
    "runbook": "Retrieved Documents",
    "sop": "Retrieved Documents",
    "historical_ticket": "Historical Tickets",
    "teams_history": "Teams Chat",
    "engineer_notes": "Engineer Notes",
}

_ORDER = ["runbook", "sop", "historical_ticket", "teams_history", "engineer_notes"]


def _hit_card(idx: int, hit: KnowledgeHit) -> None:
    color = _SOURCE_COLORS.get(hit.source_type.value, "acc")
    st.markdown(
        f'<div class="panel"><h3>#{idx} {hit.title} '
        f'<span class="tag" style="background:var(--{color})">{hit.source_type.value}</span> '
        f'<span class="tag" style="background:var(--accent-2)">{hit.similarity:.0%}</span></h3>'
        f'<div class="log-line">{hit.snippet}</div>'
        f'<div style="color:var(--text-dim);font-size:0.8rem;margin-top:0.4rem;">source: {hit.source}</div>'
        f"</div>",
        unsafe_allow_html=True,
    )
    if hit.resolved_solution:
        st.markdown(
            f'<div class="blockquote"><b>Past resolution:</b> {hit.resolved_solution}</div>',
            unsafe_allow_html=True,
        )


def _render_hit_groups(knowledge: KnowledgeResult) -> None:
    grouped: dict[str, list[KnowledgeHit]] = defaultdict(list)
    for hit in knowledge.hits:
        grouped[hit.source_type.value].append(hit)

    for doc_type in _ORDER:
        hits = grouped.get(doc_type)
        if not hits:
            continue
        label = _LABELS[doc_type]
        with st.expander(f"{label} ({len(hits)})", expanded=True):
            for i, hit in enumerate(hits, 1):
                _hit_card(i, hit)


def render() -> None:
    render_header()
    res = active_result()
    if not res:
        st.info("Run an analysis first.")
        return

    knowledge = res.knowledge
    st.markdown("### Retrieval Query")
    st.markdown(f'<div class="blockquote"><i>{knowledge.query}</i></div>', unsafe_allow_html=True)

    cols = st.columns(3)
    cols[0].metric("Results", len(knowledge.hits))
    cols[1].metric("Best similarity", f"{knowledge.top.similarity:.0%}" if knowledge.top else "-")
    cols[2].metric("Top source", knowledge.top.source_type.value if knowledge.top else "-")

    st.markdown("#### Agentic RAG Attempts")
    if knowledge.attempts:
        attempt_rows = [
            {
                "Attempt": attempt.attempt,
                "Rewritten": "Yes" if attempt.rewritten else "No",
                "Query": attempt.query,
                "Before": attempt.hits_before,
                "Validated": attempt.relevant_hits,
                "Sufficient": "Yes" if attempt.evaluation.is_sufficient else "No",
                "Reason": attempt.evaluation.reason,
            }
            for attempt in knowledge.attempts
        ]
        st.dataframe(attempt_rows, use_container_width=True, hide_index=True)
    else:
        st.caption("No retrieval attempt history recorded.")

    if knowledge.insufficient_evidence:
        st.error(
            "Insufficient evidence after three bounded retrieval attempts. "
            "Manual review or escalation is required."
        )

    if not knowledge.hits:
        st.warning("No relevant document found.")
        st.info("No similar historical incident found. Recommendations are based only on log analysis.")
        return

    has_historical = any(
        h.source_type.value == "historical_ticket"
        and h.similarity >= settings.knowledge_similarity_threshold
        for h in knowledge.hits
    )
    _render_hit_groups(knowledge)

    st.markdown("#### Evidence Attribution")
    for hit in knowledge.hits:
        st.caption(
            f"{hit.source_type.value}: {hit.source} | "
            f"similarity {hit.similarity:.0%} | "
            f"{hit.validation_reason or 'validated'}"
        )

    if not has_historical:
        st.info(
            "No similar historical incident found. Recommendations are based only on log analysis."
        )
