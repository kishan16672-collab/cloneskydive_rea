"""Exact ffmpeg rendering of declarative EditPlans, plus SRT authoring."""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

from ..config import VideoConfig
from .base import EditPlan, TimeRange
from .probe import VideoToolError, find_tool, probe_video
from .transcribe import write_srt

__all__ = ["write_srt", "filter_escape", "build_render_command", "render_plan", "export_clip"]


def filter_escape(value: str) -> str:
    """Escape a path or text value for use inside an ffmpeg filter expression."""
    return (
        value.replace("\\", "/")
        .replace(":", r"\:")
        .replace("'", r"\'")
        .replace("%", r"\%")
    )


def _find_font_file() -> Path | None:
    """Locate a reliable TrueType font so drawtext works without fontconfig setup."""
    candidates: list[Path] = []
    windir = os.environ.get("WINDIR")
    if windir:
        fonts = Path(windir) / "Fonts"
        candidates += [fonts / "arial.ttf", fonts / "segoeui.ttf", fonts / "calibri.ttf"]
    candidates += [
        Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
        Path("/System/Library/Fonts/Helvetica.ttc"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
    ]
    for path in candidates:
        if path.is_file():
            return path
    return None


def _title_filter(title: str, duration_s: float, config: VideoConfig, tmp_dir: Path) -> str:
    """Build a drawtext filter that uses a textfile (avoids quoting issues on Windows)."""
    title_file = tmp_dir / "title.txt"
    title_file.write_text(title, encoding="utf-8")
    path = filter_escape(str(title_file))
    font = _find_font_file()
    font_part = f"fontfile='{filter_escape(str(font))}':" if font else ""
    return (
        f"drawtext={font_part}textfile='{path}':fontcolor=white:fontsize=48:borderw=2:"
        f"bordercolor=black@0.8:box=1:boxcolor=black@0.45:boxborderw=16:"
        f"x=(w-text_w)/2:y=h*0.12:enable='between(t,0,{duration_s:.3f})'"
    )


def build_render_command(
    plan: EditPlan,
    config: VideoConfig,
    *,
    srt_path: Path | None = None,
    title_file_dir: Path | None = None,
) -> list[str]:
    """Assemble the ffmpeg argv for an :class:`EditPlan` without running it."""
    ffmpeg = find_tool("ffmpeg", config.ffmpeg)
    info = probe_video(plan.source, config)
    keep = plan.keep_ranges or [TimeRange(0.0, info.duration)]
    output = plan.output.expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)

    video_parts: list[str] = []
    audio_parts: list[str] = []
    concat_inputs: list[str] = []
    for idx, r in enumerate(keep):
        video_parts.append(f"[0:v]trim=start={r.start:.3f}:end={r.end:.3f},setpts=PTS-STARTPTS[v{idx}]")
        concat_inputs.append(f"[v{idx}]")
        if info.has_audio:
            audio_parts.append(f"[0:a]atrim=start={r.start:.3f}:end={r.end:.3f},asetpts=PTS-STARTPTS[a{idx}]")
            concat_inputs.append(f"[a{idx}]")

    filters = video_parts + audio_parts
    has_audio = info.has_audio
    concat_out = "[vcat][acat]" if has_audio else "[vcat]"
    filters.append(f"{''.join(concat_inputs)}concat=n={len(keep)}:v=1:a={int(has_audio)}{concat_out}")

    chain: list[str] = []
    label = "vcat"
    if plan.title:
        tmp_dir = title_file_dir or Path(tempfile.gettempdir())
        chain.append(_title_filter(plan.title, config.title_duration_s, config, tmp_dir))
    if srt_path is not None and plan.captions:
        chain.append(f"subtitles='{filter_escape(str(srt_path))}'")
    if chain:
        # scale keeps even dimensions required by yuv420p/H.264.
        chain.append("scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p")
        filters.append(f"[{label}]{','.join(chain)}[vout]")
        label = "vout"

    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(plan.source)]
    cmd += ["-filter_complex", ";".join(filters), "-map", f"[{label}]"]
    if has_audio:
        cmd += ["-map", "[acat]"]
    cmd += [
        "-c:v", "libx264",
        "-crf", str(config.crf),
        "-preset", config.preset,
        "-pix_fmt", "yuv420p",
    ]
    if has_audio:
        cmd += ["-c:a", "aac", "-b:a", "160k"]
    cmd += ["-movflags", "+faststart", str(output)]
    return cmd


def render_plan(plan: EditPlan, config: VideoConfig) -> Path:
    """Render an edit plan to an MP4 on the user's machine."""
    if not plan.source.is_file():
        raise VideoToolError(f"Source video not found: {plan.source}")
    output = plan.output.expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)

    srt_path: Path | None = None
    with tempfile.TemporaryDirectory(prefix="deskagent-video-") as tmp:
        if plan.captions:
            srt_path = plan.srt_path or output.with_suffix(".srt")
            write_srt(plan.captions, srt_path)
        cmd = build_render_command(plan, config, srt_path=srt_path, title_file_dir=Path(tmp))
        result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise VideoToolError(f"ffmpeg render failed (exit {result.returncode}): {result.stderr.strip()[-800:]}")
    if not output.is_file():
        raise VideoToolError(f"ffmpeg finished but no output was written to {output}")
    return output


def export_clip(
    path: str | Path,
    start: float,
    end: float,
    output: str | Path,
    config: VideoConfig,
) -> Path:
    """Extract a single exact time range into a new MP4."""
    from .base import TimeRange

    if end <= start:
        raise VideoToolError("Clip end must be greater than start")
    source = Path(path).expanduser().resolve()
    plan = EditPlan(
        source=source,
        output=Path(output).expanduser().resolve(),
        keep_ranges=[TimeRange(start, end)],
    )
    return render_plan(plan, config)
