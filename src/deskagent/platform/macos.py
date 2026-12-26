"""macOS backend: Quartz CGEvent input, Retina point mapping, TCC checks.

Required macOS permissions:
  * System Settings > Privacy & Security > Screen Recording (for mss capture)
  * System Settings > Privacy & Security > Accessibility (for CGEvent input)
"""

from __future__ import annotations

import time

from ..geometry import CaptureRegion
from .base import PlatformBackend, WindowInfo

try:
    import Quartz
except ImportError:  # pragma: no cover - only available on macOS with pyobjc
    Quartz = None

# macOS ANSI virtual keycodes (US layout).
KEYCODE_MAP: dict[str, int] = {
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7,
    "c": 8, "v": 9, "`": 10, "b": 11, "q": 12, "w": 13, "e": 14, "r": 15,
    "y": 16, "t": 17, "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23,
    "=": 24, "9": 25, "7": 26, "-": 27, "8": 28, "0": 29, "]": 30, "o": 31,
    "u": 32, "[": 33, "i": 34, "p": 35, "l": 37, "j": 38, "'": 39, "k": 40,
    ";": 41, "\\": 42, ",": 43, "/": 44, "n": 45, "m": 46, ".": 47,
    "enter": 36, "return": 36, "tab": 48, "space": 49, "backspace": 51,
    "esc": 53, "escape": 53, "capslock": 57,
    "shift": 56, "lshift": 56, "rshift": 60,
    "ctrl": 59, "control": 59, "lctrl": 59, "rctrl": 62,
    "alt": 58, "lalt": 58, "ralt": 61,
    "cmd": 55, "command": 55, "meta": 55, "super": 55,
    "up": 126, "down": 125, "left": 123, "right": 124,
    "home": 115, "end": 119, "pageup": 116, "pagedown": 121, "delete": 117,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97,
    "f7": 98, "f8": 100, "f9": 101, "f10": 109, "f11": 103, "f12": 111,
}

MOUSE_EVENTS = {
    "left": (Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp, Quartz.kCGMouseButtonLeft)
    if Quartz else (1, 2, 0),
    "right": (Quartz.kCGEventRightMouseDown, Quartz.kCGEventRightMouseUp, Quartz.kCGMouseButtonRight)
    if Quartz else (3, 4, 1),
    "middle": (Quartz.kCGEventOtherMouseDown, Quartz.kCGEventOtherMouseUp, Quartz.kCGMouseButtonCenter)
    if Quartz else (8, 9, 2),
}


def _require_quartz() -> None:
    if Quartz is None:
        raise RuntimeError("pyobjc-framework-Quartz is required on macOS: pip install '.[macos]'")


def _post(event: object) -> None:
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)


class MacOSBackend(PlatformBackend):
    name = "macos"

    def virtual_desktop(self) -> CaptureRegion:
        _require_quartz()
        displays = Quartz.CGGetActiveDisplayList(16, None, None)
        rects = []
        for display_id in displays[1]:
            bounds = Quartz.CGDisplayBounds(display_id)
            rects.append((int(bounds.origin.x), int(bounds.origin.y), int(bounds.size.width), int(bounds.size.height)))
        if not rects:
            return CaptureRegion(0, 0, 0, 0)
        left = min(r[0] for r in rects)
        top = min(r[1] for r in rects)
        right = max(r[0] + r[2] for r in rects)
        bottom = max(r[1] + r[3] for r in rects)
        return CaptureRegion(left, top, right - left, bottom - top)

    def pixels_to_event_coords(self, x: int, y: int) -> tuple[float, float]:
        """Quartz events use global display *points*; mss captures physical pixels."""
        _require_quartz()
        display = Quartz.CGMainDisplayID()
        bounds = Quartz.CGDisplayBounds(display)
        points_w = bounds.size.width
        scale = Quartz.CGDisplayPixelsWide(display) / points_w if points_w else 1.0
        return x / scale, y / scale

    def foreground_window(self) -> WindowInfo | None:
        _require_quartz()
        from AppKit import NSWorkspace

        app = NSWorkspace.sharedWorkspace().frontmostApplication()
        if app is None:
            return None
        pid = app.processIdentifier()
        app_name = app.localizedName() or ""
        windows = Quartz.CGWindowListCopyWindowInfo(
            Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements,
            Quartz.kCGNullWindowID,
        ) or []
        for win in windows:
            if win.get("kCGWindowOwnerPID") != pid or win.get("kCGWindowLayer") != 0:
                continue
            title = win.get("kCGWindowName") or ""
            bounds = win.get("kCGWindowBounds") or {}
            rect = CaptureRegion(
                int(bounds.get("X", 0)),
                int(bounds.get("Y", 0)),
                int(bounds.get("Width", 0)),
                int(bounds.get("Height", 0)),
            )
            return WindowInfo(title=title, app_name=app_name, rect=rect if rect.width > 0 else None)
        return WindowInfo(title="", app_name=app_name, rect=None)

    def find_window(self, title_contains: str) -> WindowInfo | None:
        _require_quartz()
        needle = title_contains.casefold()
        windows = Quartz.CGWindowListCopyWindowInfo(
            Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements,
            Quartz.kCGNullWindowID,
        ) or []
        for win in windows:
            if win.get("kCGWindowLayer") != 0:
                continue
            title = win.get("kCGWindowName") or ""
            if title and (not needle or needle in title.casefold()):
                bounds = win.get("kCGWindowBounds") or {}
                scale = self._retina_scale()
                rect = CaptureRegion(
                    round(int(bounds.get("X", 0)) * scale),
                    round(int(bounds.get("Y", 0)) * scale),
                    round(int(bounds.get("Width", 0)) * scale),
                    round(int(bounds.get("Height", 0)) * scale),
                )
                return WindowInfo(title=title, app_name=win.get("kCGWindowOwnerName") or "", rect=rect)
        return None

    def _retina_scale(self) -> float:
        display = Quartz.CGMainDisplayID()
        bounds = Quartz.CGDisplayBounds(display)
        return Quartz.CGDisplayPixelsWide(display) / bounds.size.width if bounds.size.width else 1.0

    def move_mouse(self, x: int, y: int) -> None:
        _require_quartz()
        px, py = self.pixels_to_event_coords(x, y)
        _post(Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventMouseMoved, (px, py), Quartz.kCGMouseButtonLeft))

    def mouse_button(self, button: str, down: bool, x: int | None = None, y: int | None = None) -> None:
        _require_quartz()
        if button not in MOUSE_EVENTS:
            raise ValueError(f"Unsupported mouse button: {button}")
        down_type, up_type, cg_button = MOUSE_EVENTS[button]
        px, py = self.pixels_to_event_coords(
            x if x is not None else self._current_mouse_pixels()[0],
            y if y is not None else self._current_mouse_pixels()[1],
        )
        event_type = down_type if down else up_type
        _post(Quartz.CGEventCreateMouseEvent(None, event_type, (px, py), cg_button))

    def _current_mouse_pixels(self) -> tuple[int, int]:
        event = Quartz.CGEventCreate(None)
        point = Quartz.CGEventGetLocation(event)
        scale = self._retina_scale()
        return round(point.x * scale), round(point.y * scale)

    def scroll(self, direction: str, amount: int, unit: str, x: int | None = None, y: int | None = None) -> None:
        _require_quartz()
        if x is not None and y is not None:
            self.move_mouse(x, y)
        units = Quartz.kCGScrollEventUnitPixel if unit == "pixels" else Quartz.kCGScrollEventUnitLine
        if direction in ("up", "down"):
            delta = -amount if direction == "up" else amount
            _post(Quartz.CGEventCreateScrollWheelEvent(None, units, 1, delta))
        elif direction in ("left", "right"):
            delta = -amount if direction == "left" else amount
            _post(Quartz.CGEventCreateScrollWheelEvent(None, units, 2, 0, delta))
        else:
            raise ValueError(f"Unsupported scroll direction: {direction}")

    def _key_event(self, key: str, down: bool) -> None:
        key = key.strip().lower()
        if key in KEYCODE_MAP:
            event = Quartz.CGEventCreateKeyboardEvent(None, KEYCODE_MAP[key], down)
            _post(event)
            return
        # Fallback: Unicode string event for keys outside the ANSI map.
        if len(key) == 1:
            event = Quartz.CGEventCreateKeyboardEvent(None, 0, down)
            Quartz.CGEventKeyboardSetUnicodeString(event, 1, key)
            _post(event)
            return
        raise ValueError(f"Unsupported key name: {key!r}")

    def key_down(self, key: str) -> None:
        _require_quartz()
        self._key_event(key, True)

    def key_up(self, key: str) -> None:
        _require_quartz()
        self._key_event(key, False)

    def type_text(self, text: str, interval_ms: int = 0) -> None:
        _require_quartz()
        for ch in text:
            event = Quartz.CGEventCreateKeyboardEvent(None, 0, True)
            Quartz.CGEventKeyboardSetUnicodeString(event, len(ch), ch)
            _post(event)
            up = Quartz.CGEventCreateKeyboardEvent(None, 0, False)
            Quartz.CGEventKeyboardSetUnicodeString(up, len(ch), ch)
            _post(up)
            if interval_ms > 0:
                time.sleep(interval_ms / 1000.0)

    def check_permissions(self) -> dict[str, bool]:
        _require_quartz()
        accessibility = False
        try:
            from ApplicationServices import AXIsProcessTrusted

            accessibility = bool(AXIsProcessTrusted())
        except Exception:
            pass
        screen = False
        try:
            screen = Quartz.CGDisplayCreateImage(Quartz.CGMainDisplayID()) is not None
        except Exception:
            pass
        return {"screen": screen, "input": accessibility}
