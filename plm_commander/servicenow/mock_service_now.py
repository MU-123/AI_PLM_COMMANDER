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
from plm_commander.models import Incident, IncidentState


class MockServiceNow:
    """Thread-safe JSON-backed fake ServiceNow."""

    def __init__(self, data_dir: Path | None = None) -> None:
        self._lock = threading.RLock()
        self.data_dir = data_dir or settings.incident_dir
        self.store_path = self.data_dir / "incidents_store.json"
        self._incidents: dict[str, Incident] = {}
        self.dirty = False

    # -- persistence helpers -------------------------------------------
    def _load(self) -> None:
        if self._incidents or not self.store_path.exists():
            return
        try:
            raw = json.loads(self.store_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for number, data in raw.items():
                    self._incidents[number] = Incident.model_validate(data)
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("Could not load mock ServiceNow store: {}", exc)

    def _save(self) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {k: v.model_dump(mode="json") for k, v in self._incidents.items()}
        self.store_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    def reset(self) -> None:
        """Clear all in-memory incidents and delete the persisted store.

        Used by the seed to rebuild the dataset deterministically from the
        per-incident JSON files each start.
        """
        with self._lock:
            self._incidents.clear()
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
            self._incidents[incident.number] = incident
            self._save()
            logger.info("Mock SN created incident {}", incident.number)
            return incident

    def update_incident(self, incident: Incident) -> Incident:
        with self._lock:
            self._load()
            incident.updated_at = datetime.now(timezone.utc)
            self._incidents[incident.number] = incident
            self._save()
            return incident

    def delete_incident(self, number: str) -> bool:
        with self._lock:
            self._load()
            if number in self._incidents:
                del self._incidents[number]
                self._save()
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
            incident.updated_at = datetime.now(timezone.utc)
            self._save()
            return incident

    def set_ai_analysis(self, number: str, analysis: dict) -> Incident:
        with self._lock:
            incident = self.get_incident(number)
            if not incident:
                raise KeyError(f"Incident {number} not found")
            incident.ai_analysis = analysis
            incident.updated_at = datetime.now(timezone.utc)
            self._save()
            return incident

    def set_state(self, number: str, state: str | IncidentState) -> Incident:
        with self._lock:
            incident = self.get_incident(number)
            if not incident:
                raise KeyError(f"Incident {number} not found")
            incident.state = IncidentState(state)
            incident.updated_at = datetime.now(timezone.utc)
            if incident.state == IncidentState.RESOLVED and not incident.resolved_at:
                incident.resolved_at = incident.updated_at
            self._save()
            return incident


_default = MockServiceNow()


def get_service_now() -> MockServiceNow:
    return _default