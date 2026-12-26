"""OS-specific input, DPI, and window-inspection backends."""

from __future__ import annotations

import sys

from .base import PlatformBackend, WindowInfo

__all__ = ["PlatformBackend", "WindowInfo", "get_platform_backend"]


def get_platform_backend() -> PlatformBackend:
    if sys.platform == "win32":
        from .windows import WindowsBackend

        return WindowsBackend()
    if sys.platform == "darwin":
        from .macos import MacOSBackend

        return MacOSBackend()
    from .linux import LinuxBackend

    return LinuxBackend()
