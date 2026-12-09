"""Log Analysis agent.

Parses the incident-specific application log, groups error lines by detected
signature, counts occurrences and builds the summary from the actual parsed
data. Each incident carries its own log file (Incident.log_file); the default
application log is used as a fallback.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from loguru import logger

from plm_commander.agents.base import Agent
from plm_commander.config import settings
from plm_commander.models import AnalysisResult, EventStatus, LogAnalysisResult, LogEvidence
from plm_commander.signatures import SIGNATURES

_LINE_RE = re.compile(
    r"(?P<ts>\S+\s+\S+)\s+(?P<level>DEBUG|INFO|WARN|ERROR|FATAL|TRACE)\s+"
    r"(?P<svc>\S+)\s+(?P<body>.*)"
)
_MSG_RE = re.compile(r'(?:msg|message)="?(?P<msg>[^"]*)"?')
_SVC_RE = re.compile(r"\bsvc=([^\s]+)")

# Every signature above indicates a fault worth surfacing as evidence.
ROOT_CAUSE_SIGNATURES = tuple(etype for _, etype in SIGNATURES)


def parse_log(text: str) -> LogAnalysisResult:
    """Parse raw log text into LogAnalysisResult grouped by error type."""
    counter: Counter[str] = Counter()
    first_seen: dict[str, LogEvidence] = {}

    lines = [ln for ln in text.splitlines() if ln.strip()]
    for ln in lines:
        lmatch = _LINE_RE.match(ln)
        if not lmatch:
            continue
        body = lmatch.group("body")
        msg = ""
        mmsg = _MSG_RE.search(ln)
        if mmsg:
            msg = mmsg.group("msg").strip()
        for sig, etype in SIGNATURES:
            if sig.search(body) or sig.search(msg):
                counter[etype] += 1
                if etype not in first_seen:
                    svc_match = _SVC_RE.search(ln)
                    svc = svc_match.group(1) if svc_match else lmatch.group("svc")
                    first_seen[etype] = LogEvidence(
                        line=ln,
                        timestamp=lmatch.group("ts"),
                        level=lmatch.group("level"),
                        message=msg or body,
                        service=svc,
                        error_type=etype,
                        count=1,
                    )
                else:
                    first_seen[etype].count = counter[etype]
                break

    total_lines = len(lines)
    errors_found = sum(v for k, v in counter.items() if k in ROOT_CAUSE_SIGNATURES)
    evidence = list(first_seen.values())
    evidence.sort(key=lambda e: e.count, reverse=True)
    primary = evidence[0] if evidence else None

    if primary:
        summary = (
            f"Parsed {total_lines} log lines from '{primary.service}'. Detected "
            f"{errors_found} error(s) across {len(evidence)} signature(s); dominant "
            f"signature '{primary.error_type}' with {primary.count} occurrence(s)."
        )
    else:
        summary = f"No known error signature found in {total_lines} log lines."

    return LogAnalysisResult(
        total_lines=total_lines,
        errors_found=errors_found,
        primary_error=primary,
        evidence=evidence,
        summary=summary,
    )


class LogAnalysisAgent(Agent):
    name = "Log Analysis"
    source_path: Path = settings.log_path

    def parse(self, text: str) -> LogAnalysisResult:
        return parse_log(text)

    def resolve_source(self, incident) -> Path:
        """Pick the incident-specific log file when present."""
        if incident and incident.log_file:
            candidate = settings.project_dir / "data" / "logs" / incident.log_file
            if candidate.exists():
                return candidate
        return self.source_path

    def load_source(self, path: Path | None = None) -> str:
        path = path or self.source_path
        if path.exists():
            return path.read_text(encoding="utf-8", errors="replace")
        logger.warning("Log source not found: {}", path)
        return ""

    def run(self, ctx: AnalysisResult) -> AnalysisResult:
        path = self.resolve_source(ctx.incident)
        ctx.log_analysis = self.parse(self.load_source(path))
        return ctx


class LogAnalysisRunner(LogAnalysisAgent):
    def __init__(self, source_path=None, emit=None):
        if source_path is not None:
            self.source_path = source_path
        self._emit = emit

    def run(self, ctx: AnalysisResult) -> AnalysisResult:
        path = self.resolve_source(ctx.incident)
        if self._emit:
            self._emit(self.name, EventStatus.RUNNING.value, "Parsing application logs", str(path))
        ctx = super().run(ctx)
        if self._emit:
            primary = ctx.log_analysis.primary_error
            msg = (
                f"{ctx.log_analysis.errors_found} errors; primary={primary.error_type} x{primary.count}"
                if primary
                else "no errors"
            )
            self._emit(self.name, EventStatus.COMPLETED.value, msg, ctx.log_analysis.summary)
        return ctx