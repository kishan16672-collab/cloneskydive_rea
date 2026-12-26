"""Action safety policy: app blocklists and confirmation rules."""

from __future__ import annotations

import re
from collections.abc import Callable

from ..config import SafetyConfig
from ..platform.base import WindowInfo
from ..schema import Action, ClickAction, DoneAction, HotkeyAction, TypeAction


class ActionBlocked(Exception):
    """Action rejected outright by policy."""


class ConfirmationRequired(Exception):
    """Action requires explicit user confirmation before execution."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


TERMINAL_NAMES = (
    "terminal", "powershell", "cmd.exe", "command prompt", "bash", "zsh",
    "iterm", "windowsterminal", "conemu", "xterm", "gnome-terminal", "konsole",
)


class SafetyPolicy:
    def __init__(self, config: SafetyConfig, confirm_callback: Callable[[str], bool] | None = None) -> None:
        self.config = config
        self.confirm_callback = confirm_callback
        self._patterns = [re.compile(p) for p in config.confirm_patterns]

    def _window_text(self, window: WindowInfo | None) -> str:
        if window is None:
            return ""
        return f"{window.app_name} {window.title}".casefold()

    def is_blocked_app(self, window: WindowInfo | None) -> bool:
        text = self._window_text(window)
        if not text:
            return False
        if any(term.casefold() in text for term in self.config.blocked_apps if term):
            return True
        if self.config.allow_only_apps and not any(
            term.casefold() in text for term in self.config.allow_only_apps if term
        ):
            return True
        return False

    def requires_confirmation(self, action: Action, window: WindowInfo | None = None) -> str | None:
        if not self.config.confirm_before_action or isinstance(action, DoneAction):
            return None
        if isinstance(action, TypeAction):
            for pattern in self._patterns:
                if pattern.search(action.text):
                    return f"Text matches sensitive pattern {pattern.pattern!r}"
        if isinstance(action, HotkeyAction):
            combo = "+".join(sorted(k.strip().lower() for k in action.keys))
            blocked = {k.strip().lower() for k in self.config.require_confirm_on_hotkeys}
            for key in action.keys:
                if key.strip().lower() in blocked or combo in blocked:
                    return f"Hotkey {combo} requires confirmation"
        if isinstance(action, ClickAction) and self._window_text(window):
            text = self._window_text(window)
            if any(name in text for name in TERMINAL_NAMES):
                return "Clicking inside a terminal requires confirmation"
        return None

    def check(self, action: Action, window: WindowInfo | None = None) -> None:
        if self.is_blocked_app(window):
            raise ActionBlocked("Foreground app is blocked by safety policy")
        reason = self.requires_confirmation(action, window)
        if reason is not None:
            if self.confirm_callback is None:
                raise ConfirmationRequired(reason)
            if not self.confirm_callback(f"{type(action).__name__}: {reason}"):
                raise ActionBlocked(f"User declined confirmation: {reason}")
