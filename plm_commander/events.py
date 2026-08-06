"""In-memory event bus powering the live agent execution timeline.

Events are appended as agents run and are consumed by the Streamlit UI
and the FastAPI timeline endpoint. Backed by threading-safe storage.
"""

from __future__ import annotations

import threading
from collections import deque
from datetime import datetime, timezone


class TimelineEvent:
    """A single step in the live agent execution timeline."""

    def __init__(
        self,
        agent: str,
        status: str,
        message: str = "",
        detail: str = "",
        index: int = 0,
        duration_ms: float | None = None,
    ) -> None:
        self.agent = agent
        self.status = status
        self.message = message
        self.detail = detail
        self.index = index
        self.duration_ms = duration_ms
        self.ts = datetime.now(timezone.utc).isoformat()

    def to_dict(self) -> dict:
        return {
            "agent": self.agent,
            "status": self.status,
            "message": self.message,
            "detail": self.detail,
            "index": self.index,
            "ts": self.ts,
            "duration_ms": self.duration_ms,
        }


class EventBus:
    """Thread-safe ordered collection of timeline events."""

    def __init__(self, maxlen: int = 500) -> None:
        self._lock = threading.Lock()
        self._events: deque[TimelineEvent] = deque(maxlen=maxlen)
        self._counter = 0

    def emit(
        self,
        agent: str,
        status: str,
        message: str = "",
        detail: str = "",
        duration_ms: float | None = None,
    ) -> TimelineEvent:
        with self._lock:
            ev = TimelineEvent(agent, status, message, detail, self._counter, duration_ms)
            self._counter += 1
            self._events.append(ev)
        return ev

    def clear(self) -> None:
        with self._lock:
            self._events.clear()

    def snapshot(self) -> list[dict]:
        with self._lock:
            return [e.to_dict() for e in self._events]

    @property
    def last_index(self) -> int:
        return self._counter


# A module-level bus reused across the app so agents and UI share one timeline.
bus = EventBus()