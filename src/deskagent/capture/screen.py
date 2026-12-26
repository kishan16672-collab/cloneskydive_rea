"""mss-backed screen capture with monitor, window, and region targeting."""

from __future__ import annotations

from dataclasses import dataclass

from PIL import Image

from ..config import CaptureConfig
from ..geometry import CaptureRegion
from ..platform import get_platform_backend
from .base import Frame, ScreenCapture


@dataclass(frozen=True)
class MonitorInfo:
    index: int
    region: CaptureRegion
    is_primary: bool


class MSSScreenCapture(ScreenCapture):
    """Cross-platform capture using mss (GDI on Windows, CoreGraphics on macOS)."""

    def __init__(self) -> None:
        try:
            import mss
        except ImportError as exc:
            raise RuntimeError("mss is required for screen capture: pip install mss") from exc
        self._sct = mss.mss()
        self._backend = get_platform_backend()
        self._backend.set_dpi_awareness()

    def virtual_region(self) -> CaptureRegion:
        m = self._sct.monitors[0]
        return CaptureRegion(int(m["left"]), int(m["top"]), int(m["width"]), int(m["height"]))

    def monitors(self) -> list[tuple[int, CaptureRegion, bool]]:
        # mss monitors[0] is the combined virtual screen; real monitors start at 1.
        virtual = self.virtual_region()
        primary = virtual
        result: list[tuple[int, CaptureRegion, bool]] = []
        for idx, m in enumerate(self._sct.monitors[1:], start=1):
            region = CaptureRegion(
                int(m["left"]), int(m["top"]), int(m["width"]), int(m["height"])
            )
            if idx == 1:
                primary = region
            result.append((idx, region, idx == 1))
        if not result:
            result.append((0, virtual, True))
        return result

    def target_region(self, config: CaptureConfig) -> CaptureRegion:
        virtual = self.virtual_region()
        monitors = self.monitors()

        if config.target == "all":
            return virtual

        if config.target == "primary":
            for idx, region, _ in monitors:
                if idx == config.monitor_index:
                    return region
            return monitors[0][1]

        if config.target == "region":
            assert config.region is not None
            requested = CaptureRegion(*map(int, config.region))
            clipped = virtual.intersection(requested)
            if clipped is None:
                raise ValueError("Configured capture.region is outside the virtual desktop")
            return clipped

        if config.target == "window":
            info = self._backend.find_window(config.window_title_contains)
            if info is None or info.rect is None:
                raise ValueError(
                    f"No visible window matching {config.window_title_contains!r} was found"
                )
            clipped = virtual.intersection(info.rect)
            if clipped is None:
                raise ValueError("Matched window is outside the virtual desktop")
            return clipped

        raise ValueError(f"Unknown capture target: {config.target}")

    def grab(self, region: CaptureRegion) -> Frame:
        monitor = {
            "left": region.left,
            "top": region.top,
            "width": region.width,
            "height": region.height,
        }
        raw = self._sct.grab(monitor)
        # mss returns BGRA (or RGBX) bytes with a bottom-up/top-down layout handled by mss.
        image = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        return Frame(image=image, region=region, monitor_index=0)

    def close(self) -> None:
        self._sct.close()
