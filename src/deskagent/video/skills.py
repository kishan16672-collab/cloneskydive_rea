"""Reusable local video-editing skills exposed to the CLI and desktop agent."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ..config import VideoConfig
from .audio import compute_keep_ranges, detect_silences
from .base import EditPlan, TimeRange, invert_ranges, merge_ranges
from .probe import VideoToolError, probe_video
from .transcribe import build_captions, find_retake_ranges, prune_segments, transcribe_video


def _default_output(source: Path, config: VideoConfig, output: Path | None, suffix: str) -> Path:
    return (output or (config.output_dir / f"{source.stem}_{suffix}.mp4")).expanduser().resolve()


def _try_transcribe(path: Path, config: VideoConfig, notes: list[str]):
    try:
        return transcribe_video(path, config)
    except VideoToolError as exc:
        notes.append(f"Transcription skipped: {exc}")
        return []


def _silence_build(source: Path, config: VideoConfig, output: Path | None, options: dict) -> EditPlan:
    info = probe_video(source, config)
    silences = detect_silences(info.path, config)
    keep = compute_keep_ranges(info.duration, silences, config.keep_silence_s, config.min_clip_s)
    removed = info.duration - sum(r.duration for r in keep)
    notes = [f"Removed {len(silences)} silent span(s), ~{removed:.2f}s"] if info.has_audio else ["No audio track; kept full duration"]
    return EditPlan(
        source=info.path,
        output=_default_output(info.path, config, output, "clean"),
        keep_ranges=keep,
        notes=notes,
    )


def _retakes_build(source: Path, config: VideoConfig, output: Path | None, options: dict) -> EditPlan:
    info = probe_video(source, config)
    notes: list[str] = []
    segments = _try_transcribe(info.path, config, notes)
    retakes = find_retake_ranges(segments, config.retake_phrases)
    silences = detect_silences(info.path, config) if info.has_audio else []
    remove = merge_ranges([r.shrink(config.keep_silence_s) for r in silences] + retakes)
    keep = [r for r in invert_ranges(remove, info.duration) if r.duration >= config.min_clip_s]
    removed = info.duration - sum(r.duration for r in keep)
    notes.append(f"Removed {len(retakes)} retake span(s), ~{removed:.2f}s total")
    captions = build_captions(prune_segments(segments, retakes), config.caption_max_chars, keep) if segments else []
    if captions:
        notes.append(f"Re-timed {len(captions)} caption chunk(s)")
    return EditPlan(
        source=info.path,
        output=_default_output(info.path, config, output, "no_retakes"),
        keep_ranges=keep,
        captions=captions,
        notes=notes,
    )


def _captions_build(source: Path, config: VideoConfig, output: Path | None, options: dict) -> EditPlan:
    info = probe_video(source, config)
    notes: list[str] = []
    segments = _try_transcribe(info.path, config, notes)
    captions = build_captions(segments, config.caption_max_chars)
    notes.append(f"Generated {len(captions)} caption chunk(s)")
    return EditPlan(
        source=info.path,
        output=_default_output(info.path, config, output, "captioned"),
        keep_ranges=[TimeRange(0.0, info.duration)],
        captions=captions,
        notes=notes,
    )


def _polish_build(source: Path, config: VideoConfig, output: Path | None, options: dict) -> EditPlan:
    """Full talking-head polish: cut silences & retakes, burn in captions, add optional title."""
    info = probe_video(source, config)
    notes: list[str] = []
    segments = _try_transcribe(info.path, config, notes)
    retakes = find_retake_ranges(segments, config.retake_phrases)
    silences = detect_silences(info.path, config) if info.has_audio else []
    remove = merge_ranges([r.shrink(config.keep_silence_s) for r in silences] + retakes)
    keep = [r for r in invert_ranges(remove, info.duration) if r.duration >= config.min_clip_s]
    removed = info.duration - sum(r.duration for r in keep)
    captions = build_captions(prune_segments(segments, retakes), config.caption_max_chars, keep) if segments else []
    notes.append(f"Cut ~{removed:.2f}s of silence/retakes; {len(captions)} caption chunk(s)")
    title = options.get("title")
    if title:
        notes.append(f"Title: {title}")
    return EditPlan(
        source=info.path,
        output=_default_output(info.path, config, output, "polished"),
        keep_ranges=keep,
        captions=captions,
        title=title,
        notes=notes,
    )


@dataclass(frozen=True)
class VideoSkill:
    name: str
    description: str
    build: Callable[[Path, VideoConfig, Path | None, dict], EditPlan]

    def plan(self, source: str | Path, config: VideoConfig, output: str | Path | None = None, **options) -> EditPlan:
        return self.build(Path(source).expanduser().resolve(), config, Path(output) if output else None, options)


VIDEO_SKILLS: dict[str, VideoSkill] = {
    "cut_silence": VideoSkill(
        "cut_silence",
        "Remove dead air using ffmpeg silence detection (exact frame-level cuts)",
        _silence_build,
    ),
    "remove_retakes": VideoSkill(
        "remove_retakes",
        "Use local Whisper to find false starts ('sorry', 'let me start over') and cut them plus silences",
        _retakes_build,
    ),
    "captions": VideoSkill(
        "captions",
        "Transcribe locally with Whisper and burn in SRT subtitles",
        _captions_build,
    ),
    "polish": VideoSkill(
        "polish",
        "Full edit: cut silences + retakes, burn in captions, optional title card",
        _polish_build,
    ),
}


def get_skill(name: str) -> VideoSkill:
    try:
        return VIDEO_SKILLS[name]
    except KeyError as exc:
        raise VideoToolError(f"Unknown video skill '{name}'. Available: {', '.join(VIDEO_SKILLS)}") from exc
