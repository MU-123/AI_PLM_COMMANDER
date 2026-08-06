"""Seed the mock ServiceNow from the per-incident JSON dataset.

Each incident lives in data/incidents/<NUMBER>.json and carries its own log
file reference and expected root cause/resolutions. The store is rebuilt from
these files so every run starts deterministic and data-driven.
"""

from __future__ import annotations

import json
from pathlib import Path

from loguru import logger

from plm_commander.config import settings
from plm_commander.models import Incident
from plm_commander.servicenow.mock_service_now import MockServiceNow


def _load_specs(incident_dir: Path | None = None) -> list[dict]:
    d = incident_dir or settings.incident_dir
    specs: list[dict] = []
    if not d.exists():
        return specs
    for path in sorted(d.glob("*.json")):
        if not path.name.startswith("INC"):
            continue
        try:
            specs.append(json.loads(path.read_text(encoding="utf-8")))
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("Skipping incident dataset {}: {}", path.name, exc)
    return specs


def seed(service_now: MockServiceNow | None = None) -> list[Incident]:
    """Rebuild the ServiceNow store from the incident JSON dataset."""
    sn = service_now or MockServiceNow()
    sn.reset()
    created: list[Incident] = []
    for spec in _load_specs():
        inc = Incident.model_validate(spec)
        sn.create_incident(inc)
        created.append(inc)
    logger.info("Seeded {} incidents", len(created))
    return created


def list_dataset_numbers() -> list[str]:
    return [str(p.stem) for p in sorted(settings.incident_dir.glob("*.json"))]


if __name__ == "__main__":  # pragma: no cover
    items = seed()
    print(f"Seeded {len(items)} incidents: {[i.number for i in items]}")