"""Incident endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from plm_commander.services.orchestrator import default_orchestrator

router = APIRouter(prefix="/api/incidents", tags=["incidents"])


@router.get("")
def list_incidents():
    return [i.model_dump(mode="json") for i in default_orchestrator.incidents()]


@router.get("/{number}")
def get_incident(number: str):
    inc = default_orchestrator.get_incident(number)
    if not inc:
        raise HTTPException(status_code=404, detail=f"Incident {number} not found")
    return inc.model_dump(mode="json")