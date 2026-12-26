"""Capture data types and abstract interface."""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from PIL import Image

from ..config import CaptureConfig
from ..geometry import CaptureRegion


@dataclass(frozen=True)
class Frame:
    """A single captured frame in physical virtual-desktop pixel coordinates."""

    image: Image.Image
    region: CaptureRegion
    monitor_index: int = 0
    captured_at: float = field(default_factory=time.monotonic)
    encoded: bytes | None = None
    mime: str = "image/jpeg"

    @property
    def width(self) -> int:
        return self.image.width

    @property
    def height(self) -> int:
        return self.image.height


class ScreenCapture(ABC):
    """Backend contract for grabbing a rectangular region of the desktop."""

    @abstractmethod
    def virtual_region(self) -> CaptureRegion:
        """Full virtual desktop bounds in physical pixels."""

    @abstractmethod
    def monitors(self) -> list[tuple[int, CaptureRegion, bool]]:
        """Return ``(monitor_index, region, is_primary)`` tuples."""

    @abstractmethod
    def target_region(self, config: CaptureConfig) -> CaptureRegion:
        """Resolve the configured capture target to physical pixels."""

    @abstractmethod
    def grab(self, region: CaptureRegion) -> Frame:
        """Capture ``region`` as an RGB PIL Image (no disk writes)."""

    def close(self) -> None:
        """Release backend resources."""
