"""RCA and dashboard endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Response
from loguru import logger

from plm_commander.services.analytics import dashboard_summary, mock_trend_extension
from plm_commander.services.orchestrator import default_orchestrator

router = APIRouter(prefix="/api", tags=["rca", "dashboard"])


@router.get("/incidents/{number}/rca")
def get_rca(number: str):
    inc = default_orchestrator.get_incident(number)
    if not inc:
        raise HTTPException(status_code=404, detail=f"Incident {number} not found")
    analysis = inc.ai_analysis or {}
    report_md = analysis.get("report_markdown", "")
    return {"number": number, "report_markdown": report_md, "analysis": analysis}


@router.get("/incidents/{number}/rca/download")
def download_rca(number: str):
    inc = default_orchestrator.get_incident(number)
    if not inc:
        raise HTTPException(status_code=404, detail=f"Incident {number} not found")
    analysis = inc.ai_analysis or {}
    report_md = analysis.get("report_markdown", "")
    filename = f"{number}_rca.md"
    return Response(
        content=report_md or "# No report generated",
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/dashboard")
def get_dashboard():
    incidents = default_orchestrator.incidents()
    summary = dashboard_summary(incidents)
    summary["trend_extension"] = mock_trend_extension()
    return summary