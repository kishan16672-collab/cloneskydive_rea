"""Core data types for time ranges, transcripts, and edit plans."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class TimeRange:
    """Half-open interval [start, end) in seconds."""

    start: float
    end: float

    def __post_init__(self) -> None:
        if self.end < self.start:
            raise ValueError(f"Invalid time range: {self.start} > {self.end}")

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)

    def shrink(self, margin: float) -> TimeRange:
        start = self.start + margin
        end = self.end - margin
        return TimeRange(start, max(start, end))


def merge_ranges(ranges: list[TimeRange], tolerance: float = 0.01) -> list[TimeRange]:
    """Sort and merge overlapping or nearly adjacent ranges."""
    ordered = sorted((r for r in ranges if r.duration > 0), key=lambda r: r.start)
    merged: list[TimeRange] = []
    for item in ordered:
        if merged and item.start <= merged[-1].end + tolerance:
            prev = merged[-1]
            merged[-1] = TimeRange(prev.start, max(prev.end, item.end))
        else:
            merged.append(item)
    return merged


def invert_ranges(ranges: list[TimeRange], total_duration: float, min_length: float = 0.0) -> list[TimeRange]:
    """Return the gaps between ``ranges`` within [0, total_duration]."""
    if total_duration <= 0:
        return []
    result: list[TimeRange] = []
    cursor = 0.0
    for r in merge_ranges(ranges):
        start = min(total_duration, max(0.0, r.start))
        end = min(total_duration, max(start, r.end))
        if start > cursor and (start - cursor) >= min_length:
            result.append(TimeRange(cursor, start))
        cursor = max(cursor, end)
    if total_duration > cursor and (total_duration - cursor) >= min_length:
        result.append(TimeRange(cursor, total_duration))
    return result


@dataclass(frozen=True)
class DetectedSilence(TimeRange):
    pass


@dataclass(frozen=True)
class TranscriptSegment:
    start: float
    end: float
    text: str
    words: tuple[tuple[float, float, str], ...] = ()

    @property
    def as_range(self) -> TimeRange:
        return TimeRange(self.start, self.end)


@dataclass(frozen=True)
class Caption:
    start: float
    end: float
    text: str
    index: int = 0

    def to_srt(self, index: int | None = None) -> str:
        return (
            f"{index if index is not None else self.index}\n"
            f"{_srt_time(self.start)} --> {_srt_time(self.end)}\n"
            f"{self.text}\n"
        )


def _srt_time(seconds: float) -> str:
    ms = max(0, round(seconds * 1000))
    hours, ms = divmod(ms, 3_600_000)
    minutes, ms = divmod(ms, 60_000)
    secs, millis = divmod(ms, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


@dataclass(frozen=True)
class VideoInfo:
    path: Path
    duration: float
    width: int
    height: int
    fps: float
    has_audio: bool

    def to_dict(self) -> dict[str, object]:
        return {
            "path": str(self.path),
            "duration_s": round(self.duration, 3),
            "width": self.width,
            "height": self.height,
            "fps": round(self.fps, 3),
            "has_audio": self.has_audio,
        }


@dataclass
class EditPlan:
    """Declarative edit description rendered by :func:`editor.render_plan`."""

    source: Path
    output: Path
    keep_ranges: list[TimeRange] = field(default_factory=list)
    captions: list[Caption] = field(default_factory=list)
    title: str | None = None
    srt_path: Path | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def kept_duration(self) -> float:
        return sum(r.duration for r in self.keep_ranges)

    def to_dict(self) -> dict[str, object]:
        return {
            "source": str(self.source),
            "output": str(self.output),
            "kept_ranges": [{"start": round(r.start, 3), "end": round(r.end, 3)} for r in self.keep_ranges],
            "kept_duration_s": round(self.kept_duration, 3),
            "title": self.title,
            "caption_count": len(self.captions),
            "notes": self.notes,
        }
