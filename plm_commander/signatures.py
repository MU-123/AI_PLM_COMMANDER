"""Shared error-signature inference for logs and knowledge metadata."""

from __future__ import annotations

import re

SIGNATURES: list[tuple[re.Pattern, str]] = [
    (
        re.compile(r"Connection timeout while accessing ENOVIA|cannot reach ENOVIA", re.IGNORECASE),
        "ENOVIA_CONNECTION_TIMEOUT",
    ),
    (re.compile(r"Check-in transaction aborted", re.IGNORECASE), "CHECKIN_ABORTED"),
    (
        re.compile(r"Login failed|Invalid credentials|account locked|login rejected", re.IGNORECASE),
        "SESSION_AUTH",
    ),
    (
        re.compile(r"File upload failed|storage quota exceeded|cannot allocate temp space", re.IGNORECASE),
        "UPLOAD_FAILED",
    ),
    (
        re.compile(
            r"Cannot obtain a license|license server is unavailable|"
            r"license checkout failed|FLEXlm not responding",
            re.IGNORECASE,
        ),
        "LICENSE_UNAVAILABLE",
    ),
    (
        re.compile(r"Workflow approval failed|routing configuration missing", re.IGNORECASE),
        "WORKFLOW_APPROVAL_FAILED",
    ),
    (
        re.compile(
            r"Connection timeout while accessing database|database connection|pool exhausted",
            re.IGNORECASE,
        ),
        "DB_CONNECTION_TIMEOUT",
    ),
    (
        re.compile(r"Synchronization failed|target endpoint unreachable|sync job aborted", re.IGNORECASE),
        "SYNC_FAILED",
    ),
    (
        re.compile(r"BOM import failed|invalid material reference|import error", re.IGNORECASE),
        "BOM_IMPORT_FAILED",
    ),
    (
        re.compile(r"CPU utilization (?:is )?(?:above|exceeded|at) 9\d%|high CPU utilization", re.IGNORECASE),
        "HIGH_CPU_UTILIZATION",
    ),
    (
        re.compile(r"PLM application service unavailable|application service health check failed", re.IGNORECASE),
        "PLM_SERVICE_UNAVAILABLE",
    ),
]
KNOWN_SIGNATURES = frozenset(signature for _, signature in SIGNATURES)


def infer_error_signature(text: str) -> str:
    """Infer the canonical error signature from incident or log text."""
    for pattern, signature in SIGNATURES:
        if pattern.search(text):
            return signature
    return ""


def is_known_error_signature(signature: str) -> bool:
    return signature in KNOWN_SIGNATURES
