"""Execute validated actions against the OS with kill-switch and policy gates."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

from ..config import AgentConfig
from ..core.state import AgentState
from ..debug.recorder import DebugRecorder
from ..geometry import CaptureRegion, NormalizedPoint, normalized_to_pixels
from ..overlay.overlay import OverlayController
from ..overlay.shapes import OverlayPrimitive
from ..platform.base import PlatformBackend
from ..safety.killswitch import KillSwitch
from ..safety.policy import ActionBlocked, ConfirmationRequired, SafetyPolicy
from ..schema import (
    Action,
    ClickAction,
    DoneAction,
    DoubleClickAction,
    DragAction,
    DrawOverlayAction,
    HotkeyAction,
    RightClickAction,
    ScrollAction,
    TypeAction,
    WaitAction,
)

log = logging.getLogger("deskagent.control")


@dataclass(frozen=True)
class ActionResult:
    action_type: str
    ok: bool
    detail: str = ""
    skipped: bool = False


class ActionExecutor:
    def __init__(
        self,
        *,
        backend: PlatformBackend,
        region: CaptureRegion,
        config: AgentConfig,
        policy: SafetyPolicy,
        killswitch: KillSwitch,
        overlay: OverlayController | None = None,
        recorder: DebugRecorder | None = None,
        status_callback: Callable[[str], None] | None = None,
        reticle_ms: int = 400,
    ) -> None:
        self.backend = backend
        self.region = region
        self.config = config
        self.reticle_ms = reticle_ms
        self.policy = policy
        self.killswitch = killswitch
        self.overlay = overlay
        self.recorder = recorder
        self.status_callback = status_callback
        self.space = config.coordinate_space

    def _status(self, text: str) -> None:
        if self.status_callback:
            self.status_callback(text)

    def _sleep_or_stop(self, duration_ms: int) -> bool:
        """Sleep in small slices so the kill-switch is honored immediately."""
        remaining = max(0.0, duration_ms / 1000.0)
        while remaining > 0:
            if self.killswitch.triggered:
                return False
            slice_s = min(0.02, remaining)
            time.sleep(slice_s)
            remaining -= slice_s
        return not self.killswitch.triggered

    def _pixel(self, x: float, y: float) -> tuple[int, int]:
        return normalized_to_pixels(NormalizedPoint(x, y), self.region, self.space)

    def execute(self, action: Action) -> ActionResult:
        if self.killswitch.triggered:
            return ActionResult(action.type, False, "Kill-switch active", skipped=True)
        try:
            self.policy.check(action, self.backend.foreground_window())
        except ConfirmationRequired as exc:
            log.info("Action %s requires confirmation: %s", action.type, exc)
            return ActionResult(action.type, False, str(exc), skipped=True)
        except ActionBlocked as exc:
            log.warning("Action %s blocked: %s", action.type, exc)
            return ActionResult(action.type, False, str(exc), skipped=True)

        label = getattr(action, "reason", None) or action.type
        self._status(label)
        if self.overlay is not None:
            self.overlay.set_status(AgentState.ACTING, label)

        if not isinstance(action, (WaitAction, DrawOverlayAction, DoneAction)):
            self._highlight_before(action)
            if not self._sleep_or_stop(self.config.pre_action_delay_ms):
                return ActionResult(action.type, False, "Stopped before execution", skipped=True)

        try:
            detail = self._dispatch(action)
        except Exception as exc:
            log.exception("Action %s failed", action.type)
            result = ActionResult(action.type, False, str(exc))
        else:
            result = ActionResult(action.type, True, detail)

        if self.recorder:
            self.recorder.record_event({"action": action.model_dump(by_alias=True), "result": vars(result)})
        if not self._sleep_or_stop(self.config.action_delay_ms):
            return ActionResult(action.type, False, "Stopped after execution")
        return result

    def _highlight_before(self, action: Action) -> None:
        if self.overlay is None:
            return
        if isinstance(action, (ClickAction, DoubleClickAction, RightClickAction)):
            self.overlay.show_reticle(action.x, action.y, self.region, self.space, self.reticle_ms)
        elif isinstance(action, DragAction):
            self.overlay.show_shapes(
                [
                    OverlayPrimitive.reticle(action.start.x, action.start.y),
                    OverlayPrimitive(
                        kind="arrow",
                        x=action.start.x,
                        y=action.start.y,
                        to_x=action.end.x,
                        to_y=action.end.y,
                    ),
                ],
                self.region,
                self.space,
                self.reticle_ms,
            )

    def _dispatch(self, action: Action) -> str:
        if isinstance(action, ClickAction):
            self._click(action.x, action.y, action.button, action.hold_ms)
            return f"clicked {action.button} at ({action.x:.0f},{action.y:.0f})"
        if isinstance(action, DoubleClickAction):
            self._click(action.x, action.y, action.button, 0)
            if not self._sleep_or_stop(70):
                return "stopped between double-click presses"
            self._click(action.x, action.y, action.button, 0)
            return f"double-clicked at ({action.x:.0f},{action.y:.0f})"
        if isinstance(action, RightClickAction):
            self._click(action.x, action.y, "right", 0)
            return f"right-clicked at ({action.x:.0f},{action.y:.0f})"
        if isinstance(action, TypeAction):
            if action.clear_first:
                select_all = "cmd" if self.backend.name == "macos" else "ctrl"
                self.backend.hotkey([select_all, "a"])
                self.backend.key_down("backspace")
                self.backend.key_up("backspace")
            self.backend.type_text(action.text, action.interval_ms)
            return f"typed {len(action.text)} characters"
        if isinstance(action, HotkeyAction):
            self.backend.hotkey(action.keys, action.hold_ms)
            return "hotkey " + "+".join(action.keys)
        if isinstance(action, ScrollAction):
            pos = self._pixel(action.x, action.y) if action.x is not None and action.y is not None else (None, None)
            self.backend.scroll(action.direction, action.amount, action.unit, pos[0], pos[1])
            return f"scrolled {action.direction} {action.amount}"
        if isinstance(action, DragAction):
            return self._drag(action)
        if isinstance(action, WaitAction):
            self._sleep_or_stop(action.duration_ms)
            return f"waited {action.duration_ms} ms"
        if isinstance(action, DrawOverlayAction):
            if self.overlay is not None:
                self.overlay.show_shapes(
                    [OverlayPrimitive.from_schema(s) for s in action.shapes],
                    self.region,
                    self.space,
                    action.duration_ms,
                    action.status,
                )
            return f"drew {len(action.shapes)} overlay shape(s)"
        if isinstance(action, DoneAction):
            return action.summary or ("completed" if action.success else "stopped with incomplete goal")
        raise ValueError(f"Unsupported action type: {action.type}")

    def _click(self, x: float, y: float, button: str, hold_ms: int) -> None:
        px, py = self._pixel(x, y)
        self.backend.mouse_button(button, True, px, py)
        if hold_ms > 0 and not self._sleep_or_stop(hold_ms):
            pass
        self.backend.mouse_button(button, False)

    def _drag(self, action: DragAction) -> str:
        sx, sy = self._pixel(action.start.x, action.start.y)
        ex, ey = self._pixel(action.end.x, action.end.y)
        self.backend.mouse_button(action.button, True, sx, sy)
        steps = max(1, min(30, action.duration_ms // 20 or 1))
        step_delay = action.duration_ms / steps / 1000.0
        for i in range(1, steps + 1):
            if self.killswitch.triggered:
                break
            nx = round(sx + (ex - sx) * i / steps)
            ny = round(sy + (ey - sy) * i / steps)
            self.backend.move_mouse(nx, ny)
            time.sleep(step_delay)
        self.backend.mouse_button(action.button, False)
        return f"dragged ({action.start.x:.0f},{action.start.y:.0f}) -> ({action.end.x:.0f},{action.end.y:.0f})"
