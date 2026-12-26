"""Fast change detection so unchanged frames never reach the model."""

from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np
from PIL import Image

from .base import Frame


@dataclass(frozen=True)
class DiffScore:
    mad: float          # mean absolute difference, normalized to 0..1
    changed_ratio: float  # fraction of sampled pixels differing beyond tolerance


def frame_signature(image: Image.Image, size: tuple[int, int] = (160, 90)) -> np.ndarray:
    """Downsampled grayscale signature used for cheap comparisons."""
    return np.asarray(
        image.convert("L").resize(size, Image.Resampling.BILINEAR),
        dtype=np.float32,
    ) / 255.0


def compare_signatures(previous: np.ndarray, current: np.ndarray, pixel_tolerance: float = 0.04) -> DiffScore:
    delta = np.abs(current - previous)
    return DiffScore(
        mad=float(delta.mean()),
        changed_ratio=float((delta > pixel_tolerance).mean()),
    )


class FrameDiffer:
    """Gate frames by visual change plus a minimum send interval.

    ``force=True`` bypasses both checks (used for on-demand before/after-action
    captures).
    """

    def __init__(
        self,
        *,
        threshold: float = 0.015,
        changed_ratio: float = 0.02,
        min_interval_ms: int = 250,
        signature_size: tuple[int, int] = (160, 90),
        pixel_tolerance: float = 0.04,
    ) -> None:
        self.threshold = threshold
        self.changed_ratio = changed_ratio
        self.min_interval_s = max(0, min_interval_ms) / 1000.0
        self.signature_size = signature_size
        self.pixel_tolerance = pixel_tolerance
        self._last_signature: np.ndarray | None = None
        self._last_sent_at: float = 0.0

    def score(self, frame: Frame) -> DiffScore:
        current = frame_signature(frame.image, self.signature_size)
        if self._last_signature is None or self._last_signature.shape != current.shape:
            return DiffScore(mad=1.0, changed_ratio=1.0)
        return compare_signatures(self._last_signature, current, self.pixel_tolerance)

    def is_changed(self, frame: Frame, *, force: bool = False, now: float | None = None) -> tuple[bool, DiffScore]:
        current_sig = frame_signature(frame.image, self.signature_size)
        if self._last_signature is None or self._last_signature.shape != current_sig.shape:
            diff = DiffScore(mad=1.0, changed_ratio=1.0)
        else:
            diff = compare_signatures(self._last_signature, current_sig, self.pixel_tolerance)

        timestamp = now if now is not None else time.monotonic()
        if not force:
            elapsed = timestamp - self._last_sent_at
            if elapsed < self.min_interval_s:
                return False, diff
            changed = diff.mad >= self.threshold or diff.changed_ratio >= self.changed_ratio
            if not changed:
                return False, diff

        self._last_signature = current_sig
        self._last_sent_at = timestamp
        return True, diff

    def reset(self) -> None:
        self._last_signature = None
        self._last_sent_at = 0.0
