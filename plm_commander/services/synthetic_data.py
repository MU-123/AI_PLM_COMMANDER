"""Persistent SQLite store for the synthetic enterprise integrations."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from plm_commander.config import settings

_ID_NAMESPACE = uuid.UUID("cc800ccc-4e31-4c32-9cee-9fb0ab4acd4c")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


class SyntheticDataStore:
    """SQLite persistence shared by local MCP servers and the dashboard."""

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path or settings.synthetic_db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=5.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        return connection

    def _initialize(self) -> None:
        with self._connect() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS incidents (
                    number TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    state TEXT NOT NULL,
                    priority TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS jira_issues (
                    issue_key TEXT PRIMARY KEY,
                    incident_number TEXT NOT NULL UNIQUE
                        REFERENCES incidents(number) ON DELETE CASCADE,
                    summary TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    priority TEXT NOT NULL,
                    status TEXT NOT NULL,
                    assignee TEXT NOT NULL DEFAULT 'Unassigned',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS jira_comments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    issue_key TEXT NOT NULL REFERENCES jira_issues(issue_key)
                        ON DELETE CASCADE,
                    comment TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS teams_channels (
                    channel_id TEXT PRIMARY KEY,
                    incident_number TEXT NOT NULL UNIQUE
                        REFERENCES incidents(number) ON DELETE CASCADE,
                    name TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS teams_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    channel_id TEXT NOT NULL REFERENCES teams_channels(channel_id)
                        ON DELETE CASCADE,
                    incident_number TEXT NOT NULL REFERENCES incidents(number)
                        ON DELETE CASCADE,
                    sender TEXT NOT NULL,
                    message TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS monitoring_metrics (
                    id TEXT PRIMARY KEY,
                    incident_number TEXT NOT NULL REFERENCES incidents(number)
                        ON DELETE CASCADE,
                    metric TEXT NOT NULL,
                    value REAL NOT NULL,
                    unit TEXT NOT NULL,
                    status TEXT NOT NULL,
                    observed_at TEXT NOT NULL,
                    UNIQUE(incident_number, metric)
                );
                CREATE TABLE IF NOT EXISTS monitoring_events (
                    event_id TEXT PRIMARY KEY,
                    incident_number TEXT NOT NULL REFERENCES incidents(number)
                        ON DELETE CASCADE,
                    severity TEXT NOT NULL,
                    description TEXT NOT NULL,
                    occurred_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS mcp_executions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    server TEXT NOT NULL,
                    tool TEXT NOT NULL,
                    agent TEXT NOT NULL DEFAULT '',
                    success INTEGER NOT NULL,
                    arguments_json TEXT NOT NULL,
                    result_json TEXT,
                    error TEXT NOT NULL DEFAULT '',
                    duration_ms REAL NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS audit_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    entity_type TEXT NOT NULL,
                    entity_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    details_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS counters (
                    name TEXT PRIMARY KEY,
                    value INTEGER NOT NULL
                );
                INSERT OR IGNORE INTO counters(name, value)
                    VALUES ('jira_issue', 2500);
                """
            )
            execution_columns = {
                row["name"]
                for row in db.execute(
                    "PRAGMA table_info(mcp_executions)"
                ).fetchall()
            }
            if "agent" not in execution_columns:
                db.execute(
                    "ALTER TABLE mcp_executions "
                    "ADD COLUMN agent TEXT NOT NULL DEFAULT ''"
                )

    @staticmethod
    def _audit(
        db: sqlite3.Connection,
        entity_type: str,
        entity_id: str,
        action: str,
        details: Any,
    ) -> None:
        db.execute(
            """INSERT INTO audit_logs
               (entity_type, entity_id, action, details_json, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            (entity_type, entity_id, action, _json(details), _now()),
        )

    @classmethod
    def _upsert_incident(
        cls, db: sqlite3.Connection, incident: dict[str, Any]
    ) -> None:
        number = str(incident["number"])
        updated_at = str(incident.get("updated_at") or _now())
        previous = db.execute(
            "SELECT payload_json FROM incidents WHERE number=?", (number,)
        ).fetchone()
        db.execute(
            """INSERT INTO incidents
                   (number, title, state, priority, payload_json, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(number) DO UPDATE SET
                     title=excluded.title, state=excluded.state,
                     priority=excluded.priority, payload_json=excluded.payload_json,
                     updated_at=excluded.updated_at""",
                (
                    number,
                    incident.get("title", ""),
                    incident.get("state", "New"),
                    incident.get("priority", "P3"),
                    _json(incident),
                    updated_at,
            ),
        )
        if previous is None:
            cls._audit(db, "incident", number, "created", incident)
        elif previous["payload_json"] != _json(incident):
            cls._audit(
                db,
                "incident",
                number,
                "updated",
                {
                    "state": incident.get("state"),
                    "priority": incident.get("priority"),
                },
            )

    def sync_incident(self, incident: dict[str, Any]) -> dict[str, Any]:
        with self._connect() as db:
            self._upsert_incident(db, incident)
        return incident

    def delete_incident(self, number: str) -> None:
        with self._connect() as db:
            db.execute("DELETE FROM incidents WHERE number=?", (number,))

    def create_jira_issue(
        self,
        incident: dict[str, Any],
        summary: str,
        description: str = "",
        priority: str | None = None,
    ) -> dict[str, Any]:
        number = str(incident["number"])
        now = _now()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._upsert_incident(db, incident)
            row = db.execute(
                "SELECT * FROM jira_issues WHERE incident_number = ?", (number,)
            ).fetchone()
            if row is None:
                seq = db.execute(
                    "SELECT value FROM counters WHERE name='jira_issue'"
                ).fetchone()["value"]
                key = f"SUP-{seq}"
                db.execute(
                    "UPDATE counters SET value=? WHERE name='jira_issue'",
                    (seq + 1,),
                )
                db.execute(
                    """INSERT INTO jira_issues
                       (issue_key, incident_number, summary, description, priority,
                        status, assignee, created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, 'Open', 'Unassigned', ?, ?)""",
                    (
                        key, number, summary, description,
                        priority or str(incident.get("priority", "P3")), now, now,
                    ),
                )
                self._audit(db, "jira", key, "created", {"incident": number})
            else:
                key = row["issue_key"]
            return dict(
                db.execute(
                    "SELECT * FROM jira_issues WHERE incident_number = ?", (number,)
                ).fetchone()
            )

    def get_jira_issue(self, issue_key: str) -> dict[str, Any] | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM jira_issues WHERE issue_key = ?", (issue_key,)
            ).fetchone()
            return dict(row) if row else None

    def jira_issue_for_incident(
        self, incident_number: str
    ) -> dict[str, Any] | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM jira_issues WHERE incident_number=?",
                (incident_number,),
            ).fetchone()
            return dict(row) if row else None

    def update_jira_issue(
        self,
        issue_key: str,
        priority: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM jira_issues WHERE issue_key = ?", (issue_key,)
            ).fetchone()
            if row is None:
                raise KeyError(f"Jira issue {issue_key} not found")
            new_priority = priority or row["priority"]
            new_status = status or row["status"]
            db.execute(
                """UPDATE jira_issues SET priority=?, status=?, updated_at=?
                   WHERE issue_key=?""",
                (new_priority, new_status, _now(), issue_key),
            )
            self._audit(
                db, "jira", issue_key, "updated",
                {"priority": new_priority, "status": new_status},
            )
            return dict(
                db.execute(
                    "SELECT * FROM jira_issues WHERE issue_key=?", (issue_key,)
                ).fetchone()
            )

    def add_jira_comment(self, issue_key: str, comment: str) -> dict[str, Any]:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute(
                "SELECT 1 FROM jira_issues WHERE issue_key=?", (issue_key,)
            ).fetchone():
                raise KeyError(f"Jira issue {issue_key} not found")
            now = _now()
            cursor = db.execute(
                "INSERT INTO jira_comments(issue_key, comment, created_at) VALUES (?, ?, ?)",
                (issue_key, comment, now),
            )
            self._audit(db, "jira", issue_key, "commented", {"comment": comment})
            return {"id": cursor.lastrowid, "issue_key": issue_key,
                    "comment": comment, "created_at": now}

    def assign_jira_issue(self, issue_key: str, engineer: str) -> dict[str, Any]:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            cursor = db.execute(
                "UPDATE jira_issues SET assignee=?, updated_at=? WHERE issue_key=?",
                (engineer, _now(), issue_key),
            )
            if not cursor.rowcount:
                raise KeyError(f"Jira issue {issue_key} not found")
            self._audit(db, "jira", issue_key, "assigned", {"engineer": engineer})
            return dict(db.execute(
                "SELECT * FROM jira_issues WHERE issue_key=?", (issue_key,)
            ).fetchone())

    def jira_history(self, issue_key: str) -> list[dict[str, Any]]:
        with self._connect() as db:
            issue = db.execute(
                "SELECT 1 FROM jira_issues WHERE issue_key=?", (issue_key,)
            ).fetchone()
            if not issue:
                raise KeyError(f"Jira issue {issue_key} not found")
            return [
                dict(row)
                for row in db.execute(
                    """SELECT action, details_json, created_at FROM audit_logs
                       WHERE entity_type='jira' AND entity_id=?
                       UNION ALL
                       SELECT 'comment' AS action, comment AS details_json, created_at
                       FROM jira_comments WHERE issue_key=?
                       ORDER BY created_at""",
                    (issue_key, issue_key),
                )
            ]

    def create_teams_channel(
        self, incident: dict[str, Any], name: str | None = None
    ) -> dict[str, Any]:
        number = str(incident["number"])
        channel_id = str(uuid.uuid5(_ID_NAMESPACE, f"teams:{number}"))
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._upsert_incident(db, incident)
            db.execute(
                """INSERT OR IGNORE INTO teams_channels
                   (channel_id, incident_number, name, created_at)
                   VALUES (?, ?, ?, ?)""",
                (channel_id, number, name or f"incident-{number}", _now()),
            )
            row = db.execute(
                "SELECT * FROM teams_channels WHERE incident_number=?", (number,)
            ).fetchone()
            self._audit(db, "teams_channel", channel_id, "available", {"incident": number})
            return dict(row)

    def add_teams_message(
        self, incident: dict[str, Any], sender: str, message: str
    ) -> dict[str, Any]:
        number = str(incident["number"])
        channel_id = str(uuid.uuid5(_ID_NAMESPACE, f"teams:{number}"))
        now = _now()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._upsert_incident(db, incident)
            db.execute(
                """INSERT OR IGNORE INTO teams_channels
                   (channel_id, incident_number, name, created_at)
                   VALUES (?, ?, ?, ?)""",
                (channel_id, number, f"incident-{number}", now),
            )
            cursor = db.execute(
                """INSERT INTO teams_messages
                   (channel_id, incident_number, sender, message, created_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (channel_id, number, sender, message, now),
            )
            message_id = cursor.lastrowid
            self._audit(
                db, "teams_message", str(message_id), "sent",
                {"incident": number, "sender": sender},
            )
        return {"id": message_id, "incident_number": number,
                "channel_id": channel_id, "sender": sender,
                "message": message, "created_at": now}

    def teams_messages(self, incident_number: str) -> list[dict[str, Any]]:
        with self._connect() as db:
            return [
                dict(row)
                for row in db.execute(
                    """SELECT id, incident_number, sender, message, created_at
                       FROM teams_messages WHERE incident_number=? ORDER BY id""",
                    (incident_number,),
                )
            ]

    @staticmethod
    def _scenario_metrics(incident: dict[str, Any]) -> list[tuple[str, float, str, str]]:
        text = " ".join(
            str(incident.get(key, ""))
            for key in ("number", "title", "description", "expected_root_cause")
        ).lower()
        values = {
            "cpu_utilization": (34.0, "%", "healthy"),
            "memory_utilization": (58.0, "%", "healthy"),
            "application_availability": (100.0, "%", "healthy"),
            "database_connections": (82.0, "%", "healthy"),
            "enovia_connectivity": (1.0, "reachable", "healthy"),
            "application_errors": (0.0, "count", "healthy"),
        }
        if "cpu" in text or "high utilization" in text:
            values["cpu_utilization"] = (96.0, "%", "critical")
            values["application_errors"] = (14.0, "count", "warning")
        if "database" in text or "db connection" in text:
            values["database_connections"] = (100.0, "%", "critical")
            values["application_errors"] = (8.0, "count", "warning")
        if "auth" in text or "login" in text or "credential" in text:
            values["application_errors"] = (6.0, "count", "warning")
        if "unavailable" in text or "service down" in text:
            values["application_availability"] = (0.0, "%", "critical")
        if "enovia" in text or "check-in" in text or "check in" in text:
            values["enovia_connectivity"] = (0.0, "reachable", "critical")
        if incident.get("state") == "Resolved":
            values = {
                name: (value, unit, "healthy")
                for name, (value, unit, _) in values.items()
            }
            values["cpu_utilization"] = (34.0, "%", "healthy")
            values["memory_utilization"] = (58.0, "%", "healthy")
            values["application_availability"] = (100.0, "%", "healthy")
            values["database_connections"] = (82.0, "%", "healthy")
            values["enovia_connectivity"] = (1.0, "reachable", "healthy")
            values["application_errors"] = (0.0, "count", "healthy")
        return [(name, *value) for name, value in values.items()]

    def monitoring_diagnostics(self, incident: dict[str, Any]) -> dict[str, Any]:
        number = str(incident["number"])
        metrics = self._scenario_metrics(incident)
        now = _now()
        events = []
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._upsert_incident(db, incident)
            for name, value, unit, status in metrics:
                metric_id = str(uuid.uuid5(_ID_NAMESPACE, f"{number}:{name}"))
                db.execute(
                    """INSERT INTO monitoring_metrics
                       (id, incident_number, metric, value, unit, status, observed_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(incident_number, metric) DO UPDATE SET
                         value=excluded.value, unit=excluded.unit,
                         status=excluded.status, observed_at=excluded.observed_at""",
                    (metric_id, number, name, value, unit, status, now),
                )
                if status in {"critical", "warning"}:
                    event_id = str(uuid.uuid5(_ID_NAMESPACE, f"{number}:event:{name}"))
                    description = f"{name} reported {value} {unit} ({status})"
                    db.execute(
                        """INSERT INTO monitoring_events
                           (event_id, incident_number, severity, description, occurred_at)
                           VALUES (?, ?, ?, ?, ?)
                           ON CONFLICT(event_id) DO UPDATE SET
                             severity=excluded.severity,
                             description=excluded.description""",
                        (event_id, number, status, description, now),
                    )
                    events.append({"event_id": event_id, "severity": status,
                                   "description": description})
            metric_rows = [
                dict(row) for row in db.execute(
                    "SELECT metric, value, unit, status, observed_at FROM monitoring_metrics "
                    "WHERE incident_number=? ORDER BY metric", (number,)
                )
            ]
            self._audit(db, "incident", number, "monitoring_diagnostics",
                        {"events": len(events)})
        return {"incident_number": number, "metrics": metric_rows, "events": events}

    def record_mcp_execution(
        self,
        server: str,
        tool: str,
        success: bool,
        arguments: dict[str, Any],
        result: Any,
        error: str,
        duration_ms: float,
        agent: str = "",
    ) -> None:
        with self._connect() as db:
            db.execute(
                """INSERT INTO mcp_executions
                   (server, tool, agent, success, arguments_json, result_json,
                    error, duration_ms, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (server, tool, agent, int(success), _json(arguments),
                 _json(result) if success else None, error, duration_ms, _now()),
            )
            self._audit(
                db, "mcp_tool", f"{server}/{tool}",
                "succeeded" if success else "failed",
                {"duration_ms": duration_ms, "error": error},
            )

    def mcp_executions(self) -> list[dict[str, Any]]:
        """Return persisted MCP invocations in execution order."""
        with self._connect() as db:
            rows = db.execute(
                """SELECT id, server, tool, agent, success, arguments_json,
                          result_json, error, duration_ms, created_at
                   FROM mcp_executions ORDER BY id"""
            ).fetchall()
        return [
            {
                "id": row["id"],
                "server": row["server"],
                "tool": row["tool"],
                "agent": row["agent"],
                "success": bool(row["success"]),
                "arguments": json.loads(row["arguments_json"]),
                "result": (
                    json.loads(row["result_json"])
                    if row["result_json"] is not None
                    else None
                ),
                "error": row["error"],
                "duration_ms": row["duration_ms"],
                "timestamp": row["created_at"],
            }
            for row in rows
        ]

    def record_mcp_approval(
        self,
        server: str,
        tool: str,
        approved: bool,
        approver: str,
        reason: str,
        incident_number: str = "",
    ) -> None:
        """Persist a console approval decision in the shared audit log."""
        with self._connect() as db:
            self._audit(
                db,
                "mcp_tool",
                f"{server}/{tool}",
                "approval_decision",
                {
                    "server": server,
                    "tool": tool,
                    "decision": "approved" if approved else "rejected",
                    "approver": approver,
                    "reason": reason,
                    "incident_number": incident_number,
                },
            )

    def mcp_approval_decisions(self) -> list[dict[str, Any]]:
        """Return persisted MCP console approval decisions, newest first."""
        with self._connect() as db:
            rows = db.execute(
                """SELECT id, entity_id, details_json, created_at
                   FROM audit_logs
                   WHERE entity_type='mcp_tool' AND action='approval_decision'
                   ORDER BY id DESC"""
            ).fetchall()
        return [
            {
                "id": row["id"],
                "tool": row["entity_id"],
                **json.loads(row["details_json"]),
                "timestamp": row["created_at"],
            }
            for row in rows
        ]

    def execution_summary(self) -> dict[str, Any]:
        with self._connect() as db:
            summary = db.execute(
                """SELECT COUNT(*) AS total,
                          SUM(CASE WHEN success=1 THEN 1 ELSE 0 END) AS successful,
                          SUM(CASE WHEN success=0 THEN 1 ELSE 0 END) AS failed
                   FROM mcp_executions"""
            ).fetchone()
            last = db.execute(
                """SELECT server, tool, created_at FROM mcp_executions
                   WHERE success=1 ORDER BY id DESC LIMIT 1"""
            ).fetchone()
            recent = [
                dict(row) for row in db.execute(
                    """SELECT server, tool, success, error, duration_ms, created_at
                       FROM mcp_executions ORDER BY id DESC LIMIT 30"""
                )
            ]
            integrations = {
                table: db.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"]
                for table in (
                    "incidents", "jira_issues", "teams_channels", "teams_messages",
                    "monitoring_metrics", "monitoring_events",
                )
            }
        return {
            "total": summary["total"] or 0,
            "successful": summary["successful"] or 0,
            "failed": summary["failed"] or 0,
            "last_successful": dict(last) if last else None,
            "recent": recent,
            "integrations": integrations,
        }

    def reset(self) -> None:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            for table in (
                "jira_comments", "teams_messages", "monitoring_events",
                "monitoring_metrics", "jira_issues", "teams_channels",
                "audit_logs", "mcp_executions", "incidents",
            ):
                db.execute(f"DELETE FROM {table}")
            db.execute(
                """DELETE FROM sqlite_sequence
                   WHERE name IN (
                     'jira_comments', 'teams_messages', 'audit_logs',
                     'mcp_executions'
                   )"""
            )
            db.execute(
                "UPDATE counters SET value=2500 WHERE name='jira_issue'"
            )

    def seed_incidents(self, incidents: list[dict[str, Any]]) -> None:
        for incident in incidents:
            self.sync_incident(incident)
            self.monitoring_diagnostics(incident)


def get_synthetic_store() -> SyntheticDataStore:
    return SyntheticDataStore()
