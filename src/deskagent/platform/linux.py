"""Linux backend: X11 XTest input with xdotool fallback.

Wayland compositors restrict global input injection and screen capture; use an
X11 session (or XWayland) for full functionality. On Wayland, capture requires
a compositor ScreenCast portal and input requires ydotool/wtype with uinput.
"""

from __future__ import annotations

import shutil
import subprocess
import time

from ..geometry import CaptureRegion
from .base import PlatformBackend, WindowInfo

try:
    from Xlib import X, XK, display as xdisplay
    from Xlib.ext import xtest
except ImportError:  # pragma: no cover - optional dependency on Linux
    xdisplay = None
    xtest = None
    X = None
    XK = None

BUTTON_CODES = {"left": 1, "middle": 2, "right": 3}
SCROLL_BUTTONS = {"up": 4, "down": 5, "left": 6, "right": 7}


def _xdotool(*args: str) -> bool:
    if not shutil.which("xdotool"):
        return False
    return subprocess.run(["xdotool", *args], check=False, capture_output=True).returncode == 0


class LinuxBackend(PlatformBackend):
    name = "linux"

    def __init__(self) -> None:
        self._display = None
        if xdisplay is not None:
            try:
                self._display = xdisplay.Display()
            except Exception:
                self._display = None

    def virtual_desktop(self) -> CaptureRegion:
        if self._display is not None:
            root = self._display.screen().root
            geom = root.get_geometry()
            return CaptureRegion(0, 0, geom.width, geom.height)
        return CaptureRegion(0, 0, 0, 0)

    def foreground_window(self) -> WindowInfo | None:
        if not shutil.which("xdotool"):
            return None
        try:
            wid = subprocess.check_output(["xdotool", "getactivewindow"], text=True).strip()
            title = subprocess.check_output(["xdotool", "getwindowname", wid], text=True).strip()
            out = subprocess.check_output(["xdotool", "getwindowgeometry", "--shell", wid], text=True)
            values = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
            rect = CaptureRegion(
                int(values.get("X", 0)),
                int(values.get("Y", 0)),
                int(values.get("WIDTH", 0)),
                int(values.get("HEIGHT", 0)),
            )
            return WindowInfo(title=title, app_name="", rect=rect)
        except Exception:
            return None

    def find_window(self, title_contains: str) -> WindowInfo | None:
        if not shutil.which("xdotool"):
            return None
        needle = title_contains.casefold()
        try:
            ids = subprocess.check_output(["xdotool", "search", "--onlyvisible", "--name", "."], text=True).split()
        except Exception:
            return None
        for wid in ids:
            try:
                title = subprocess.check_output(["xdotool", "getwindowname", wid], text=True).strip()
            except Exception:
                continue
            if title and (not needle or needle in title.casefold()):
                info = self.foreground_window()
                return WindowInfo(title=title, app_name="", rect=info.rect if info else None)
        return None

    def move_mouse(self, x: int, y: int) -> None:
        if self._display is not None:
            self._display.screen().root.warp_pointer(x, y)
            self._display.sync()
        else:
            _xdotool("mousemove", str(x), str(y))

    def mouse_button(self, button: str, down: bool, x: int | None = None, y: int | None = None) -> None:
        if x is not None and y is not None:
            self.move_mouse(x, y)
        code = BUTTON_CODES.get(button)
        if code is None:
            raise ValueError(f"Unsupported mouse button: {button}")
        if self._display is not None and xtest is not None:
            xtest.fake_input(self._display, X.ButtonPress if down else X.ButtonRelease, code)
            self._display.sync()
        else:
            _xdotool("mousedown" if down else "mouseup", str(code))

    def scroll(self, direction: str, amount: int, unit: str, x: int | None = None, y: int | None = None) -> None:
        if x is not None and y is not None:
            self.move_mouse(x, y)
        button = SCROLL_BUTTONS.get(direction)
        if button is None:
            raise ValueError(f"Unsupported scroll direction: {direction}")
        for _ in range(max(1, amount)):
            if self._display is not None and xtest is not None:
                xtest.fake_input(self._display, X.ButtonPress, button)
                xtest.fake_input(self._display, X.ButtonRelease, button)
                self._display.sync()
            else:
                _xdotool("click", str(button))

    def _keycode(self, key: str) -> int | None:
        if self._display is None or XK is None:
            return None
        name = key.strip().lower()
        alias = {"ctrl": "Control_L", "control": "Control_L", "alt": "Alt_L", "shift": "Shift_L",
                 "esc": "Escape", "escape": "Escape", "enter": "Return", "return": "Return",
                 "cmd": "Super_L", "meta": "Super_L", "super": "Super_L", "space": "space"}
        keysym = XK.string_to_keysym(alias.get(name, name))
        if keysym == 0 and len(name) == 1:
            keysym = ord(name)
        return self._display.keysym_to_keycode(keysym) or None

    def key_down(self, key: str) -> None:
        code = self._keycode(key)
        if code is not None and xtest is not None:
            xtest.fake_input(self._display, X.KeyPress, code)
            self._display.sync()
        else:
            _xdotool("keydown", key)

    def key_up(self, key: str) -> None:
        code = self._keycode(key)
        if code is not None and xtest is not None:
            xtest.fake_input(self._display, X.KeyRelease, code)
            self._display.sync()
        else:
            _xdotool("keyup", key)

    def type_text(self, text: str, interval_ms: int = 0) -> None:
        if shutil.which("xdotool"):
            _xdotool("type", "--clearmodifiers", "--delay", str(interval_ms), "--", text)
            return
        for ch in text:
            self.key_down(ch)
            self.key_up(ch)
            if interval_ms > 0:
                time.sleep(interval_ms / 1000.0)

    def check_permissions(self) -> dict[str, bool]:
        return {
            "screen": True if self._display is not None or shutil.which("import") else False,
            "input": self._display is not None or shutil.which("xdotool") is not None,
            "wayland": "WAYLAND_DISPLAY" in __import__("os").environ,
        }
