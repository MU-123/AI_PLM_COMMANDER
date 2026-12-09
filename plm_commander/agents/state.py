"""Bounded agent execution state machine."""

from __future__ import annotations

from plm_commander.models import AgentExecutionState, AgentExecutionRecord, EventStatus

_ALLOWED_TRANSITIONS = {
    AgentExecutionState.IDLE: {AgentExecutionState.FETCHING},
    AgentExecutionState.FETCHING: {AgentExecutionState.ANALYZING, AgentExecutionState.FAILED},
    AgentExecutionState.ANALYZING: {AgentExecutionState.RETRIEVING, AgentExecutionState.FAILED},
    AgentExecutionState.RETRIEVING: {AgentExecutionState.ROOT_CAUSE, AgentExecutionState.FAILED},
    AgentExecutionState.ROOT_CAUSE: {AgentExecutionState.RESOLUTION, AgentExecutionState.FAILED},
    AgentExecutionState.RESOLUTION: {
        AgentExecutionState.AWAITING_APPROVAL,
        AgentExecutionState.REMEDIATING,
        AgentExecutionState.FAILED,
    },
    AgentExecutionState.AWAITING_APPROVAL: {
        AgentExecutionState.REMEDIATING,
        AgentExecutionState.ESCALATING,
        AgentExecutionState.FAILED,
    },
    AgentExecutionState.REMEDIATING: {AgentExecutionState.VERIFYING, AgentExecutionState.FAILED},
    AgentExecutionState.VERIFYING: {
        AgentExecutionState.REPORTING,
        AgentExecutionState.ESCALATING,
        AgentExecutionState.FAILED,
    },
    AgentExecutionState.ESCALATING: {AgentExecutionState.REPORTING, AgentExecutionState.FAILED},
    AgentExecutionState.REPORTING: {AgentExecutionState.PATCHING, AgentExecutionState.FAILED},
    AgentExecutionState.PATCHING: {
        AgentExecutionState.COMPLETED,
        AgentExecutionState.ESCALATED,
        AgentExecutionState.FAILED,
    },
}


class AgentStateMachine:
    """Small bounded state machine that records execution history."""

    def __init__(self) -> None:
        self.current = AgentExecutionState.IDLE
        self.history: list[AgentExecutionRecord] = []

    def reset(self) -> None:
        self.current = AgentExecutionState.IDLE
        self.history = []

    def restore(
        self,
        current: AgentExecutionState,
        history: list[AgentExecutionRecord],
    ) -> None:
        self.current = current
        self.history = history

    def transition(
        self,
        state: AgentExecutionState,
        agent: str,
        detail: str = "",
        status: EventStatus = EventStatus.RUNNING,
        error: str = "",
        attempts: int = 1,
        duration_ms: float = 0.0,
    ) -> AgentExecutionRecord:
        if state not in _ALLOWED_TRANSITIONS.get(self.current, set()):
            raise RuntimeError(
                f"Invalid agent state transition: {self.current.value} -> {state.value}"
            )
        record = AgentExecutionRecord(
            state=state,
            agent=agent,
            status=status,
            detail=detail,
            error=error,
            attempts=attempts,
            duration_ms=duration_ms,
        )
        self.current = state
        self.history.append(record)
        return record
