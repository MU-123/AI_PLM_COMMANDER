"""Mock ServiceNow implementation.

Provides full CRUD for incidents persisted to JSON, plus PLM Commander
specific helpers (work notes, AI analysis, state transitions). This stands
in for a real ServiceNow instance during demos and tests.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path

from loguru import logger

from plm_commander.config import settings
from plm_commander.models import (
    ApprovalDecision,
    Incident,
    IncidentState,
    RemediationExecution,
)
from plm_commander.services.synthetic_data import SyntheticDataStore


class MockServiceNow:
    """Thread-safe JSON-backed fake ServiceNow."""

    def __init__(self, data_dir: Path | None = None) -> None:
        self._lock = threading.RLock()
        self.data_dir = data_dir or settings.incident_dir
        self.store_path = self.data_dir / "incidents_store.json"
        self._incidents: dict[str, Incident] = {}
        self.dirty = False
        self._store_signature: tuple[int, int] | None = None
        self._synthetic = (
            SyntheticDataStore()
            if data_dir is None
            else None
        )

    def _record_history(self, incident: Incident, action: str, details: str = "") -> None:
        history = incident.extended.setdefault("history", [])
        history.append(
            {
                "action": action,
                "details": details,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        )

    def _sync_synthetic(self, incident: Incident) -> None:
        if self._synthetic is not None:
            self._synthetic.sync_incident(incident.model_dump(mode="json"))

    # -- persistence helpers -------------------------------------------
    def _load(self) -> None:
        if not self.store_path.exists():
            self._incidents.clear()
            self._store_signature = None
            return
        stat = self.store_path.stat()
        signature = (stat.st_mtime_ns, stat.st_size)
        if self._store_signature == signature:
            return
        try:
            raw = json.loads(self.store_path.read_text(encoding="utf-8"))
            incidents: dict[str, Incident] = {}
            if isinstance(raw, dict):
                for number, data in raw.items():
                    incidents[number] = Incident.model_validate(data)
            self._incidents = incidents
            self._store_signature = signature
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("Could not load mock ServiceNow store: {}", exc)

    def _save(self) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {k: v.model_dump(mode="json") for k, v in self._incidents.items()}
        self.store_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        stat = self.store_path.stat()
        self._store_signature = (stat.st_mtime_ns, stat.st_size)

    def reset(self) -> None:
        """Clear all in-memory incidents and delete the persisted store.

        Used by the seed to rebuild the dataset deterministically from the
        per-incident JSON files each start.
        """
        with self._lock:
            self._incidents.clear()
            self._store_signature = None
            if self.store_path.exists():
                self.store_path.unlink()

    # -- ServiceNowBackend interface ------------------------------------
    def get_incident(self, number: str) -> Incident | None:
        with self._lock:
            self._load()
            return self._incidents.get(number)

    def create_incident(self, incident: Incident) -> Incident:
        with self._lock:
            self._load()
            existing = self._incidents.get(incident.number)
            if existing is not None:
                return existing.model_copy(deep=True)
            self._record_history(incident, "created", incident.state.value)
            self._incidents[incident.number] = incident
            self._save()
            self._sync_synthetic(incident)
            logger.info("Mock SN created incident {}", incident.number)
            return incident

    def update_incident(self, incident: Incident) -> Incident:
        with self._lock:
            self._load()
            incident.updated_at = datetime.now(timezone.utc)
            self._record_history(incident, "updated", incident.state.value)
            self._incidents[incident.number] = incident
            self._save()
            self._sync_synthetic(incident)
            return incident

    def delete_incident(self, number: str) -> bool:
        with self._lock:
            self._load()
            if number in self._incidents:
                del self._incidents[number]
                self._save()
                if self._synthetic is not None:
                    self._synthetic.delete_incident(number)
                return True
            return False

    def list_incidents(self) -> list[Incident]:
        with self._lock:
            self._load()
            return sorted(
                (i.model_copy(deep=True) for i in self._incidents.values()),
                key=lambda i: i.created_at,
                reverse=True,
            )

    def add_work_note(self, number: str, text: str, source: str = "PLM Commander") -> Incident:
        with self._lock:
            incident = self.get_incident(number)
            if not incident:
                raise KeyError(f"Incident {number} not found")
            incident.work_notes.append(
                {
                    "ts": datetime.now(timezone.utc).isoformat(),
                    "source": source,
                    "text": text,
                }
            )
            self._record_history(incident, "work_note", text)
            incident.updated_at = datetime.now(timezone.utc)
            self._save()
            self._sync_synthetic(incident)
            return incident

    def assign_incident(
        self,
        number: str,
        assignment_group: str,
        assigned_to: str,
    ) -> Incident:
        with self._lock:
            incident = self.get_incident(number)
            if not incident:
                raise KeyError(f"Incident {number} not found")
            incident.assignment_group = assignment_group
            incident.assigned_to = assigned_to
            self._record_history(
                incident, "assigned", f"{assignment_group}: {assigned_to}"
            )
            incident.updated_at = datetime.now(timezone.utc)
            self._save()
            self._sync_synthetic(incident)
            return incident

    def set_approval_decision(
        self,
        number: str,
        decision: ApprovalDecision,
    ) -> Incident:
        with self._lock:
            incident = self.get_incident(number)
            if not incident:
                raise KeyError(f"Incident {number} not found")
            incident.approval = decision
            incident.lifecycle_status = decision.status.value
            self._record_history(incident, "approval", decision.status.value)
            incident.updated_at = datetime.now(timezone.utc)
            self._save()
            self._sync_synthetic(incident)
            return incident

    def set_remediation_result(
        self,
        number: str,
        result: RemediationExecution,
    ) -> Incident:
        with self._lock:
            incident = self.get_incident(number)
            if not incident:
                raise KeyError(f"Incident {number} not found")
            incident.remediation = result
            incident.lifecycle_status = result.status
            self._record_history(incident, "remediation", result.status)
            incident.updated_at = datetime.now(timezone.utc)
            self._save()
            self._sync_synthetic(incident)
            return incident

    def set_ai_analysis(self, number: str, analysis: dict) -> Incident:
        with self._lock:
            incident = self.get_incident(number)
            if not incident:
                raise KeyError(f"Incident {number} not found")
            incident.ai_analysis = analysis
            incident.updated_at = datetime.now(timezone.utc)
            self._save()
            self._sync_synthetic(incident)
            return incident

    def set_state(self, number: str, state: str | IncidentState) -> Incident:
        with self._lock:
            incident = self.get_incident(number)
            if not incident:
                raise KeyError(f"Incident {number} not found")
            incident.state = IncidentState(state)
            self._record_history(incident, "state_changed", incident.state.value)
            incident.updated_at = datetime.now(timezone.utc)
            if incident.state == IncidentState.RESOLVED and not incident.resolved_at:
                incident.resolved_at = incident.updated_at
            self._save()
            self._sync_synthetic(incident)
            return incident


_default = MockServiceNow()


def get_service_now() -> MockServiceNow:
    return _default