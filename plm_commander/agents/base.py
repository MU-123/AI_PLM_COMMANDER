"""Abstract agent protocol.

Agents implement the Agent ABC following the Open/Closed principle: the
orchestrator depends on this interface, and concrete behaviour can be
replaced with real implementations later.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from plm_commander.models import AnalysisResult


class Agent(ABC):
    """Base contract every PLM Commander agent satisfies."""

    name: str = "Agent"

    @abstractmethod
    def run(self, ctx: AnalysisResult) -> AnalysisResult:
        """Execute the agent's step, mutating the shared context in place and
        returning it for chaining."""
        raise NotImplementedError

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__} name={self.name!r}>"


# Re-export commonly used type alias
AgentContext = AnalysisResult

__all__ = ["Agent", "AgentContext"]