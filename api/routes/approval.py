"""Approval, remediation and verification endpoints."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException

from api.routes.mcp import invoke_mcp_tool
from api.schemas import ApprovalRequest, RemediationRequest, VerificationResponse
from plm_commander.services.orchestrator import default_orchestrator

router = APIRouter(prefix="/api/incidents", tags=["approval", "verification"])


@router.post("/{number}/approval")
def submit_approval(number: str, request: ApprovalRequest):
    if default_orchestrator.get_incident(number) is None:
        raise HTTPException(status_code=404, detail=f"Incident {number} not found")
    try:
        result = default_orchestrator.submit_approval(
            number,
            approved=request.approved,
            engineer=request.engineer,
            reason=request.reason,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return result.model_dump(mode="json")


@router.post("/{number}/remediation")
def execute_remediation(number: str, request: RemediationRequest):
    if default_orchestrator.get_incident(number) is None:
        raise HTTPException(status_code=404, detail=f"Incident {number} not found")
    if not request.approved:
        raise HTTPException(
            status_code=400,
            detail="Remediation requires explicit approval",
        )
    try:
        return asyncio.run(
            invoke_mcp_tool(
                "plm_operations",
                "execute_mock_remediation",
                {
                    "incident_number": number,
                    "action": request.action,
                    "approved": True,
                },
            )
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Mock remediation unavailable: {exc}",
        ) from exc


@router.get("/{number}/verification", response_model=VerificationResponse)
def verification_results(number: str):
    incident = default_orchestrator.get_incident(number)
    if incident is None:
        raise HTTPException(status_code=404, detail=f"Incident {number} not found")
    analysis = incident.ai_analysis or {}
    verification = analysis.get("verification")
    if verification is None:
        raise HTTPException(
            status_code=409,
            detail=f"Incident {number} has no verification result",
        )
    return {
        "incident_number": number,
        "incident_state": incident.state.value,
        "lifecycle_status": incident.lifecycle_status,
        "verification": verification,
        "approval": (
            incident.approval.model_dump(mode="json")
            if incident.approval
            else None
        ),
        "remediation": (
            incident.remediation.model_dump(mode="json")
            if incident.remediation
            else None
        ),
    }
