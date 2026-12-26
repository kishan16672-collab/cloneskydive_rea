"""Abstract OS backend for input injection and window metadata."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from ..geometry import CaptureRegion


@dataclass(frozen=True)
class WindowInfo:
    title: str
    app_name: str
    rect: CaptureRegion | None = None


class PlatformBackend(ABC):
    name: str = "base"

    def set_dpi_awareness(self) -> None:
        """Opt into per-monitor DPI awareness before any capture/input."""

    @abstractmethod
    def virtual_desktop(self) -> CaptureRegion:
        """Return the full virtual desktop in physical pixels."""

    @abstractmethod
    def foreground_window(self) -> WindowInfo | None:
        """Return info for the currently focused window (for safety policies)."""

    @abstractmethod
    def find_window(self, title_contains: str) -> WindowInfo | None:
        """Find a visible window whose title contains ``title_contains``."""

    @abstractmethod
    def move_mouse(self, x: int, y: int) -> None:
        """Move cursor to physical virtual-desktop coordinates."""

    @abstractmethod
    def mouse_button(self, button: str, down: bool, x: int | None = None, y: int | None = None) -> None:
        """Press or release a mouse button, optionally moving first."""

    @abstractmethod
    def scroll(self, direction: str, amount: int, unit: str, x: int | None = None, y: int | None = None) -> None:
        """Scroll vertically or horizontally."""

    @abstractmethod
    def key_down(self, key: str) -> None:
        """Press and hold a named key."""

    @abstractmethod
    def key_up(self, key: str) -> None:
        """Release a named key."""

    @abstractmethod
    def type_text(self, text: str, interval_ms: int = 0) -> None:
        """Type Unicode text into the focused control."""

    def hotkey(self, keys: list[str], hold_ms: int = 0) -> None:
        """Press a key combination, then release in reverse order."""
        import time

        normalized = [k.strip().lower() for k in keys if k.strip()]
        if not normalized:
            return
        for key in normalized:
            self.key_down(key)
        if hold_ms > 0:
            time.sleep(hold_ms / 1000.0)
        for key in reversed(normalized):
            self.key_up(key)

    def pixels_to_event_coords(self, x: int, y: int) -> tuple[float, float]:
        """Convert physical pixels to the coordinate space used by input events."""
        return float(x), float(y)

    def check_permissions(self) -> dict[str, bool]:
        """Best-effort detection of required OS permissions."""
        return {"screen": True, "input": True}
