"""Mock enterprise integrations.

These stand in for real Jira / Teams / Email during demos and tests. Each
exposes a small surface that can be replaced by a real client later.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from loguru import logger

from plm_commander.config import settings


class MockJira:
    """Fake Jira that logs created issues to a JSON file."""

    def __init__(self, out_path: Path | None = None) -> None:
        self.out_path = out_path or settings.data_dir / "integrations" / "jira_issues.json"

    def create_incident_task(self, incident_number: str, summary: str) -> str:
        key = f"PLMHELP-{hash(incident_number) % 90000 + 10000}"
        record = {
            "key": key,
            "incident": incident_number,
            "summary": summary,
            "created": datetime.now(timezone.utc).isoformat(),
        }
        self.out_path.parent.mkdir(parents=True, exist_ok=True)
        existing = []
        if self.out_path.exists():
            existing = json.loads(self.out_path.read_text(encoding="utf-8"))
        existing.append(record)
        self.out_path.write_text(json.dumps(existing, indent=2, ensure_ascii=False), encoding="utf-8")
        logger.info("Mock Jira created {}", key)
        return key


class MockTeams:
    """Fake Teams that logs posted messages to a JSON file."""

    def __init__(self, out_path: Path | None = None) -> None:
        self.out_path = out_path or settings.data_dir / "integrations" / "teams_messages.json"

    def post_to_channel(self, channel: str, message: str) -> str:
        record = {
            "channel": channel,
            "message": message,
            "posted": datetime.now(timezone.utc).isoformat(),
        }
        self.out_path.parent.mkdir(parents=True, exist_ok=True)
        existing = []
        if self.out_path.exists():
            existing = json.loads(self.out_path.read_text(encoding="utf-8"))
        existing.append(record)
        self.out_path.write_text(json.dumps(existing, indent=2, ensure_ascii=False), encoding="utf-8")
        logger.info("Mock Teams post to {}", channel)
        return "posted"


class MockEmail:
    """Fake email service that logs outgoing messages to a JSON file."""

    def __init__(self, out_path: Path | None = None) -> None:
        self.out_path = out_path or settings.data_dir / "integrations" / "emails.json"

    def send(self, to: str, subject: str, body: str) -> str:
        record = {
            "to": to,
            "subject": subject,
            "body": body,
            "sent": datetime.now(timezone.utc).isoformat(),
        }
        self.out_path.parent.mkdir(parents=True, exist_ok=True)
        existing = []
        if self.out_path.exists():
            existing = json.loads(self.out_path.read_text(encoding="utf-8"))
        existing.append(record)
        self.out_path.write_text(json.dumps(existing, indent=2, ensure_ascii=False), encoding="utf-8")
        logger.info("Mock Email sent to {}", to)
        return "sent"