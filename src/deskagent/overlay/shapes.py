"""Overlay drawing primitives derived from ``draw_overlay`` actions."""

from __future__ import annotations

from dataclasses import dataclass

from ..schema import OverlayShape


@dataclass(frozen=True)
class OverlayPrimitive:
    """Shape in normalized 0-1000 coordinates, rendered onto the active capture region."""

    kind: str
    x: float
    y: float
    width: float = 0.0
    height: float = 0.0
    radius: float = 0.0
    to_x: float | None = None
    to_y: float | None = None
    text: str | None = None
    color: str = "#00E5FF"
    stroke_width: int = 3

    @classmethod
    def from_schema(cls, shape: OverlayShape) -> OverlayPrimitive:
        return cls(
            kind=shape.kind,
            x=shape.x,
            y=shape.y,
            width=shape.width,
            height=shape.height,
            radius=shape.radius,
            to_x=shape.to.x if shape.to else None,
            to_y=shape.to.y if shape.to else None,
            text=shape.text,
            color=shape.color,
            stroke_width=shape.stroke_width,
        )

    @classmethod
    def reticle(cls, x: float, y: float, radius: float = 22.0, color: str = "#00E5FF") -> OverlayPrimitive:
        return cls(kind="reticle", x=x, y=y, radius=radius, color=color)
