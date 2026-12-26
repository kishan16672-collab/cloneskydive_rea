"""Agent lifecycle states and status snapshot."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum


class AgentState(str, Enum):
    IDLE = "idle"
    WATCHING = "watching"
    THINKING = "thinking"
    ACTING = "acting"
    PAUSED = "paused"
    STOPPED = "stopped"


_ALLOWED: dict[AgentState, set[AgentState]] = {
    AgentState.IDLE: {AgentState.WATCHING, AgentState.STOPPED, AgentState.PAUSED},
    AgentState.WATCHING: {AgentState.THINKING, AgentState.PAUSED, AgentState.STOPPED, AgentState.IDLE},
    AgentState.THINKING: {AgentState.ACTING, AgentState.WATCHING, AgentState.STOPPED, AgentState.PAUSED},
    AgentState.ACTING: {AgentState.THINKING, AgentState.WATCHING, AgentState.STOPPED, AgentState.PAUSED},
    AgentState.PAUSED: {AgentState.WATCHING, AgentState.STOPPED},
    AgentState.STOPPED: {AgentState.IDLE},
}


@dataclass
class StatusSnapshot:
    state: AgentState = AgentState.IDLE
    detail: str = ""
    fps: float | None = None
    diff: float | None = None
    provider: str = ""
    turn: int = 0
    updated_at: float = field(default_factory=time.monotonic)


class StateMachine:
    """Validates transitions and holds the latest status snapshot."""

    def __init__(self, provider: str = "") -> None:
        self.status = StatusSnapshot(provider=provider)

    def transition(self, state: AgentState, detail: str = "", **kwargs: object) -> StatusSnapshot:
        current = self.status.state
        if current != state and state not in _ALLOWED[current]:
            raise ValueError(f"Illegal state transition: {current.value} -> {state.value}")
        self.status.state = state
        self.status.detail = detail
        for key, value in kwargs.items():
            if hasattr(self.status, key):
                setattr(self.status, key, value)
        self.status.updated_at = time.monotonic()
        return self.status
