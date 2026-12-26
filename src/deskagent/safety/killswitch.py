"""Global Esc-twice emergency stop.

Uses ``pynput``'s global keyboard hook (low-level hook on Windows, Accessibility
permission on macOS, X11 on Linux). Triggering sets a thread-safe Event that is
checked before and after every action and during every wait.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

log = logging.getLogger("deskagent.safety")


class KillSwitch:
    def __init__(self, double_window_ms: int = 450, on_trigger: Callable[[str], None] | None = None) -> None:
        self.event = threading.Event()
        self.double_window_s = double_window_ms / 1000.0
        self.on_trigger = on_trigger
        self._last_esc: float | None = None
        self._listener: object | None = None

    @property
    def triggered(self) -> bool:
        return self.event.is_set()

    def arm(self) -> None:
        """Start the global keyboard listener. Safe to call more than once."""
        if self._listener is not None:
            return
        try:
            from pynput import keyboard
        except ImportError as exc:
            log.warning("pynput not installed; Esc-twice hotkey unavailable: %s", exc)
            return
        try:
            self._listener = keyboard.Listener(on_press=self._on_press)
            self._listener.start()  # type: ignore[attr-defined]
        except Exception as exc:
            log.warning("Could not start global keyboard listener: %s", exc)

    def _on_press(self, key: object) -> None:
        if getattr(key, "name", None) != "esc" and getattr(key, "char", None) not in ("\x1b",):
            self._last_esc = None
            return
        now = time.monotonic()
        if self._last_esc is not None and (now - self._last_esc) <= self.double_window_s:
            self.trigger("Esc pressed twice")
        else:
            self._last_esc = now

    def trigger(self, reason: str = "Stopped by user") -> None:
        if self.event.is_set():
            return
        self.event.set()
        log.warning("KILL-SWITCH ACTIVATED: %s", reason)
        if self.on_trigger:
            try:
                self.on_trigger(reason)
            except Exception:
                log.exception("Kill-switch callback failed")

    def clear(self) -> None:
        self.event.clear()
        self._last_esc = None

    def stop(self) -> None:
        if self._listener is not None:
            try:
                self._listener.stop()  # type: ignore[attr-defined]
            except Exception:
                pass
            self._listener = None
