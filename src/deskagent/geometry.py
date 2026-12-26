"""Coordinate mapping between the model's normalized grid and physical pixels.

All screen captures are expressed in *physical* pixels relative to the virtual
desktop origin (which can be negative on Windows when a monitor sits left of the
primary). The model only ever sees a 0..`coordinate_space` (default 0-1000)
grid relative to the captured frame. Keeping these two spaces explicit prevents
DPI / Retina / multi-monitor offset bugs.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import floor

DEFAULT_COORDINATE_SPACE = 1000


@dataclass(frozen=True)
class CaptureRegion:
    """Rectangle in physical virtual-desktop pixels."""

    left: int
    top: int
    width: int
    height: int

    @property
    def right(self) -> int:
        return self.left + self.width

    @property
    def bottom(self) -> int:
        return self.top + self.height

    def intersection(self, other: CaptureRegion) -> CaptureRegion | None:
        left = max(self.left, other.left)
        top = max(self.top, other.top)
        right = min(self.right, other.right)
        bottom = min(self.bottom, other.bottom)
        if right <= left or bottom <= top:
            return None
        return CaptureRegion(left, top, right - left, bottom - top)


@dataclass(frozen=True)
class NormalizedPoint:
    x: float
    y: float


@dataclass(frozen=True)
class NormalizedBox:
    x: float
    y: float
    width: float
    height: float


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def normalized_to_pixels(
    point: NormalizedPoint,
    region: CaptureRegion,
    coordinate_space: int = DEFAULT_COORDINATE_SPACE,
) -> tuple[int, int]:
    """Map a 0..`coordinate_space` point on a captured frame to physical pixels."""
    if region.width <= 0 or region.height <= 0:
        raise ValueError("Capture region must have positive width and height")
    x = clamp(point.x, 0, coordinate_space) / coordinate_space
    y = clamp(point.y, 0, coordinate_space) / coordinate_space
    # floor(x * width) + left, clamped to the region's last pixel
    px = region.left + min(region.width - 1, floor(x * region.width))
    py = region.top + min(region.height - 1, floor(y * region.height))
    return px, py


def pixels_to_normalized(
    x: float,
    y: float,
    region: CaptureRegion,
    coordinate_space: int = DEFAULT_COORDINATE_SPACE,
) -> NormalizedPoint:
    """Map physical pixels back onto the model's normalized grid."""
    if region.width <= 0 or region.height <= 0:
        raise ValueError("Capture region must have positive width and height")
    nx = clamp((x - region.left) / region.width, 0, 1) * coordinate_space
    ny = clamp((y - region.top) / region.height, 0, 1) * coordinate_space
    return NormalizedPoint(nx, ny)


def normalized_box_to_pixels(
    box: NormalizedBox,
    region: CaptureRegion,
    coordinate_space: int = DEFAULT_COORDINATE_SPACE,
) -> tuple[int, int, int, int]:
    """Return (left, top, right, bottom) physical pixel bounds."""
    left, top = normalized_to_pixels(NormalizedPoint(box.x, box.y), region, coordinate_space)
    right, bottom = normalized_to_pixels(
        NormalizedPoint(box.x + box.width, box.y + box.height), region, coordinate_space
    )
    return left, top, max(left + 1, right), max(top + 1, bottom)


def scaled_size(width: int, height: int, scale: float, max_width: int) -> tuple[int, int]:
    """Compute encoded dimensions preserving aspect ratio."""
    factor = min(scale, max_width / max(width, 1), 1.0)
    out_w = max(1, floor(width * factor))
    out_h = max(1, floor(height * factor))
    return out_w, out_h


def virtual_desktop_absolute(
    x: int,
    y: int,
    virtual_left: int,
    virtual_top: int,
    virtual_width: int,
    virtual_height: int,
) -> tuple[int, int]:
    """Convert physical virtual-desktop coordinates to Win32 0..65535 absolute mouse values."""
    if virtual_width <= 0 or virtual_height <= 0:
        raise ValueError("Virtual desktop dimensions must be positive")
    nx = clamp((x - virtual_left) / virtual_width, 0, 1)
    ny = clamp((y - virtual_top) / virtual_height, 0, 1)
    return round(nx * 65535), round(ny * 65535)
