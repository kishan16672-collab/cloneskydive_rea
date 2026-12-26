"""Status indicator styling and text formatting."""

from __future__ import annotations

from ..core.state import AgentState

STATUS_COLORS: dict[AgentState, str] = {
    AgentState.IDLE: "#94A3B8",
    AgentState.WATCHING: "#00E5FF",
    AgentState.THINKING: "#FBBF24",
    AgentState.ACTING: "#34D399",
    AgentState.PAUSED: "#FDE047",
    AgentState.STOPPED: "#F87171",
}


def format_status_line(
    state: AgentState,
    detail: str = "",
    *,
    fps: float | None = None,
    diff: float | None = None,
    provider: str = "",
) -> str:
    parts = [state.value.upper()]
    if detail:
        parts.append(detail[:80])
    meta = []
    if fps is not None:
        meta.append(f"{fps:.1f} fps")
    if diff is not None:
        meta.append(f"diff {diff:.3f}")
    if provider:
        meta.append(provider)
    if meta:
        parts.append("| " + " · ".join(meta))
    return "  ".join(parts)
