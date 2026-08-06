"""Incident Analysis agent.

Classifies an incident into a summary the rest of the pipeline can act on:
what happened, which application/module is affected, severity, and a
free-text assessment.
"""

from __future__ import annotations

import re

from plm_commander.agents.base import Agent
from plm_commander.models import AnalysisResult, EventStatus

_APP_RE = re.compile(
    r"(3DEXPERIENCE|ENOVIA|CATIA|SIMULIA|DELMIA|GEOVIA|BIOVIA)",
    re.IGNORECASE,
)
_MODULE_RE = re.compile(
    r"(check-in|checkout|search|login|session|migration|publish|download)",
    re.IGNORECASE,
)


class IncidentAnalysisAgent(Agent):
    name = "Incident Analysis"

    def run(self, ctx: AnalysisResult) -> AnalysisResult:
        inc = ctx.incident
        text = f"{inc.title} {inc.short_description} {inc.description} {inc.subcategory}"

        apps = list(dict.fromkeys(m.group(0).upper() for m in _APP_RE.finditer(text)))
        modules = list(dict.fromkeys(m.group(0).lower() for m in _MODULE_RE.finditer(text)))
        if not modules:
            modules = ["unknown"]

        apps = apps or ["3DEXPERIENCE"]
        primary_module = modules[0]

        error_hint = ""
        m = re.search(r'"(.*?)"', text)
        if m:
            error_hint = m.group(1)

        ctx.incident_analysis = {
            "what_happened": f"{inc.short_description} Error: {error_hint or 'n/a'}",
            "affected_applications": apps,
            "primary_module": primary_module,
            "severity": inc.priority.value,
            "category": inc.category,
            "subcategory": inc.subcategory,
            "assessment": (
                f"P{inc.priority.value[1]} incident affecting {', '.join(apps)} "
                f"({primary_module}). User-reported {inc.short_description.lower()}. "
                "High impact - requires immediate investigation."
            ),
        }
        return ctx


class IncidentAnalysisRunner(IncidentAnalysisAgent):
    """Emission wrapper used by the orchestrator to trace timeline events."""

    def __init__(self, emit=None):
        self._emit = emit

    def run(self, ctx: AnalysisResult) -> AnalysisResult:
        if self._emit:
            self._emit(self.name, EventStatus.RUNNING.value, "Classifying incident", ctx.incident.number)
        ctx = super().run(ctx)
        if self._emit:
            self._emit(self.name, EventStatus.COMPLETED.value, "Classification complete", str(ctx.incident_analysis.get("assessment", "")))
        return ctx