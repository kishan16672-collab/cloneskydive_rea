"""Win32 backend: per-monitor DPI awareness, SendInput, and window metadata."""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes
from pathlib import Path

from ..geometry import CaptureRegion, virtual_desktop_absolute
from .base import PlatformBackend, WindowInfo

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
KEYEVENTF_SCANCODE = 0x0008

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUT_UNION)]


user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
user32.SendInput.restype = wintypes.UINT
user32.MapVirtualKeyW.argtypes = (wintypes.UINT, wintypes.UINT)
user32.MapVirtualKeyW.restype = wintypes.UINT

VK_MAP: dict[str, int] = {
    "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "return": 0x0D,
    "shift": 0x10, "ctrl": 0x11, "control": 0x11, "alt": 0x12,
    "pause": 0x13, "capslock": 0x14, "esc": 0x1B, "escape": 0x1B,
    "space": 0x20, "pageup": 0x21, "pagedown": 0x22, "end": 0x23, "home": 0x24,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "printscreen": 0x2C, "insert": 0x2D, "delete": 0x2E,
    "win": 0x5B, "meta": 0x5B, "super": 0x5B, "command": 0x5B,
    "cmd": 0x5B, "apps": 0x5D,
    "numlock": 0x90, "scrolllock": 0x91,
    "lshift": 0xA0, "rshift": 0xA1, "lctrl": 0xA2, "rctrl": 0xA3,
    "lalt": 0xA4, "ralt": 0xA5,
    ";": 0xBA, "=": 0xBB, ",": 0xBC, "-": 0xBD, ".": 0xBE, "/": 0xBF,
    "`": 0xC0, "[": 0xDB, "\\": 0xDC, "]": 0xDD, "'": 0xDE,
}
for _ch in "abcdefghijklmnopqrstuvwxyz":
    VK_MAP[_ch] = ord(_ch.upper())
for _digit in "0123456789":
    VK_MAP[_digit] = ord(_digit)
for _i in range(1, 25):
    VK_MAP[f"f{_i}"] = 0x6F + _i

EXTENDED_VKS = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B, 0x5D, 0xA3, 0xA5}

BUTTON_DOWN = {
    "left": MOUSEEVENTF_LEFTDOWN,
    "right": MOUSEEVENTF_RIGHTDOWN,
    "middle": MOUSEEVENTF_MIDDLEDOWN,
}
BUTTON_UP = {
    "left": MOUSEEVENTF_LEFTUP,
    "right": MOUSEEVENTF_RIGHTUP,
    "middle": MOUSEEVENTF_MIDDLEUP,
}


def _mouse_event(dx: int = 0, dy: int = 0, data: int = 0, flags: int = 0) -> None:
    inp = INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(dx, dy, data, flags, 0, 0))
    if user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT)) != 1:
        raise OSError(f"SendInput mouse event failed: {ctypes.get_last_error()}")


def _keyboard_event(vk: int = 0, scan: int = 0, flags: int = 0) -> None:
    inp = INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(vk, scan, flags, 0, 0))
    if user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT)) != 1:
        raise OSError(f"SendInput keyboard event failed: {ctypes.get_last_error()}")


class WindowsBackend(PlatformBackend):
    name = "win32"

    def set_dpi_awareness(self) -> None:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        try:
            user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
            user32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
            if not user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
                user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            try:
                user32.SetProcessDPIAware()
            except Exception:
                pass

    def virtual_desktop(self) -> CaptureRegion:
        return CaptureRegion(
            user32.GetSystemMetrics(SM_XVIRTUALSCREEN),
            user32.GetSystemMetrics(SM_YVIRTUALSCREEN),
            user32.GetSystemMetrics(SM_CXVIRTUALSCREEN),
            user32.GetSystemMetrics(SM_CYVIRTUALSCREEN),
        )

    def _window_info(self, hwnd: int) -> WindowInfo | None:
        length = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value

        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        app_name = ""
        proc = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        if proc:
            try:
                size = wintypes.DWORD(1024)
                name_buf = ctypes.create_unicode_buffer(1024)
                if kernel32.QueryFullProcessImageNameW(proc, 0, name_buf, ctypes.byref(size)):
                    app_name = Path(name_buf.value).stem
            finally:
                kernel32.CloseHandle(proc)

        rect_struct = wintypes.RECT()
        rect = None
        if user32.GetWindowRect(hwnd, ctypes.byref(rect_struct)):
            rect = CaptureRegion(
                rect_struct.left,
                rect_struct.top,
                rect_struct.right - rect_struct.left,
                rect_struct.bottom - rect_struct.top,
            )
        return WindowInfo(title=title, app_name=app_name, rect=rect)

    def foreground_window(self) -> WindowInfo | None:
        hwnd = user32.GetForegroundWindow()
        return self._window_info(hwnd) if hwnd else None

    def find_window(self, title_contains: str) -> WindowInfo | None:
        matches: list[WindowInfo] = []
        needle = title_contains.casefold()

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def callback(hwnd: int, _lparam: int) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            info = self._window_info(hwnd)
            if info and info.title and (not needle or needle in info.title.casefold()):
                matches.append(info)
                return False  # stop enumeration
            return True

        user32.EnumWindows(callback, 0)
        return matches[0] if matches else None

    def move_mouse(self, x: int, y: int) -> None:
        vd = self.virtual_desktop()
        abs_x, abs_y = virtual_desktop_absolute(x, y, vd.left, vd.top, vd.width, vd.height)
        _mouse_event(abs_x, abs_y, 0, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK)

    def mouse_button(self, button: str, down: bool, x: int | None = None, y: int | None = None) -> None:
        if x is not None and y is not None:
            self.move_mouse(x, y)
        flags = (BUTTON_DOWN if down else BUTTON_UP).get(button)
        if flags is None:
            raise ValueError(f"Unsupported mouse button: {button}")
        _mouse_event(0, 0, 0, flags)

    def scroll(self, direction: str, amount: int, unit: str, x: int | None = None, y: int | None = None) -> None:
        if x is not None and y is not None:
            self.move_mouse(x, y)
        step = 1 if unit == "pixels" else 120
        delta = amount * step
        if direction in ("up", "down"):
            _mouse_event(0, 0, delta if direction == "up" else -delta, MOUSEEVENTF_WHEEL)
        elif direction in ("left", "right"):
            _mouse_event(0, 0, delta if direction == "right" else -delta, MOUSEEVENTF_HWHEEL)
        else:
            raise ValueError(f"Unsupported scroll direction: {direction}")

    def _vk(self, key: str) -> int:
        key = key.strip().lower()
        if key in VK_MAP:
            return VK_MAP[key]
        if len(key) == 1 and key.isascii() and key.isalnum():
            return ord(key.upper())
        raise ValueError(f"Unsupported key name: {key!r}")

    def key_down(self, key: str) -> None:
        vk = self._vk(key)
        scan = user32.MapVirtualKeyW(vk, 0)
        flags = KEYEVENTF_SCANCODE | (KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0)
        _keyboard_event(0, scan, flags)

    def key_up(self, key: str) -> None:
        vk = self._vk(key)
        scan = user32.MapVirtualKeyW(vk, 0)
        flags = KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP | (KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0)
        _keyboard_event(0, scan, flags)

    def type_text(self, text: str, interval_ms: int = 0) -> None:
        # UTF-16 code units cover the full Unicode range including emoji.
        units = [int.from_bytes(text.encode("utf-16-le")[i : i + 2], "little") for i in range(0, len(text.encode("utf-16-le")), 2)]
        for unit in units:
            _keyboard_event(0, unit, KEYEVENTF_UNICODE)
            _keyboard_event(0, unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)
            if interval_ms > 0:
                time.sleep(interval_ms / 1000.0)

    def check_permissions(self) -> dict[str, bool]:
        awareness = -1
        try:
            ctx = user32.GetThreadDpiAwarenessContext()
            awareness = user32.GetAwarenessFromDpiAwarenessContext(ctx)
        except Exception:
            pass
        return {"screen": True, "input": True, "dpi_aware": awareness > 0}
