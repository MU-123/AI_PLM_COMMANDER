"""Analyze + timeline endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from loguru import logger

from plm_commander.events import bus
from plm_commander.services.orchestrator import default_orchestrator

router = APIRouter(prefix="/api", tags=["analyze"])


@router.post("/incidents/{number}/analyze")
def analyze_incident(number: str):
    try:
        result = default_orchestrator.analyze(number)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("Analysis failed for {}", number)
        raise HTTPException(status_code=500, detail=f"Analysis failed: {exc}")
    return {
        "number": result.incident.number,
        "duration_seconds": result.duration_seconds,
        "result": result.model_dump(mode="json"),
        "timeline": result.timeline,
    }


@router.get("/incidents/{number}/timeline")
def get_timeline(number: str):
    if not default_orchestrator.get_incident(number):
        raise HTTPException(status_code=404, detail=f"Incident {number} not found")
    return bus.snapshot()