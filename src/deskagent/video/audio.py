"""Silence detection via ffmpeg's silencedetect filter."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from ..config import VideoConfig
from .base import DetectedSilence, TimeRange, invert_ranges, merge_ranges
from .probe import VideoToolError, find_tool, probe_video

_START = re.compile(r"silence_start:\s*([0-9.]+)")
_END = re.compile(r"silence_end:\s*([0-9.]+)")


def parse_silencedetect(stderr: str) -> list[DetectedSilence]:
    """Parse ``ffmpeg -af silencedetect`` stderr into silence intervals."""
    silences: list[DetectedSilence] = []
    open_start: float | None = None
    for line in stderr.splitlines():
        s = _START.search(line)
        if s:
            open_start = float(s.group(1))
            continue
        e = _END.search(line)
        if e and open_start is not None:
            end = float(e.group(1))
            if end > open_start:
                silences.append(DetectedSilence(open_start, end))
            open_start = None
    if open_start is not None:
        # ffmpeg sometimes omits the final silence_end on truncated streams.
        silences.append(DetectedSilence(open_start, open_start))
    return merge_ranges([r for r in silences if r.duration > 0])


def detect_silences(path: str | Path, config: VideoConfig) -> list[DetectedSilence]:
    """Find silent stretches in a video's audio track."""
    source = Path(path).expanduser().resolve()
    ffmpeg = find_tool("ffmpeg", config.ffmpeg)
    filt = f"silencedetect=noise={config.silence_threshold_db}dB:d={config.min_silence_s}"
    cmd = [ffmpeg, "-hide_banner", "-nostats", "-i", str(source), "-af", filt, "-f", "null", "-"]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise VideoToolError(f"Silence detection failed: {result.stderr.strip()[-500:]}")
    return parse_silencedetect(result.stderr)


def compute_keep_ranges(
    duration: float,
    silences: list[TimeRange],
    keep_silence_s: float = 0.12,
    min_clip_s: float = 0.20,
) -> list[TimeRange]:
    """Invert silence ranges into the speech/video segments to keep."""
    padded = [r.shrink(keep_silence_s) for r in silences]
    return [r for r in invert_ranges(padded, duration) if r.duration >= min_clip_s]


def plan_silence_cleanup(path: str | Path, config: VideoConfig, output: Path | None = None) -> tuple[list[TimeRange], float]:
    info = probe_video(path, config)
    silences = detect_silences(info.path, config)
    keep = compute_keep_ranges(info.duration, silences, config.keep_silence_s, config.min_clip_s)
    removed = info.duration - sum(r.duration for r in keep)
    return keep, removed
