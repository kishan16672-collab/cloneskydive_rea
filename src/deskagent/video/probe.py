"""Tool discovery and ffprobe metadata extraction."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from ..config import VideoConfig
from .base import VideoInfo


class VideoToolError(RuntimeError):
    """Raised when ffmpeg/ffprobe or a video operation fails."""


def find_tool(name: str, configured: str = "") -> str:
    """Resolve an executable from config or PATH, with a helpful error."""
    candidate = configured or name
    found = shutil.which(candidate)
    if found:
        return found
    if Path(candidate).is_file():
        return candidate
    raise VideoToolError(
        f"Cannot find '{candidate}' on PATH. Install ffmpeg (e.g. 'winget install Gyan.FFmpeg' "
        "on Windows, 'brew install ffmpeg' on macOS, 'apt install ffmpeg' on Linux) or set "
        f"video.{name} in config.yaml to the full executable path."
    )


def probe_video(path: str | Path, config: VideoConfig) -> VideoInfo:
    """Read duration, resolution, frame rate, and audio presence via ffprobe."""
    source = Path(path).expanduser().resolve()
    if not source.is_file():
        raise VideoToolError(f"Video file not found: {source}")
    ffprobe = find_tool("ffprobe", config.ffprobe)
    cmd = [
        ffprobe,
        "-v", "error",
        "-show_entries", "format=duration:stream=index,codec_type,width,height,r_frame_rate",
        "-of", "json",
        str(source),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise VideoToolError(f"ffprobe failed: {result.stderr.strip()[:500]}")
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise VideoToolError("ffprobe returned non-JSON output") from exc

    duration = float((data.get("format") or {}).get("duration") or 0.0)
    width = height = 0
    fps = 0.0
    has_audio = False
    for stream in data.get("streams") or []:
        if stream.get("codec_type") == "video" and not width:
            width = int(stream.get("width") or 0)
            height = int(stream.get("height") or 0)
            rate = str(stream.get("r_frame_rate") or "0/1")
            if "/" in rate:
                num, _, den = rate.partition("/")
                try:
                    fps = float(num) / float(den) if float(den) else 0.0
                except ValueError:
                    fps = 0.0
        elif stream.get("codec_type") == "audio":
            has_audio = True
    return VideoInfo(path=source, duration=duration, width=width, height=height, fps=fps, has_audio=has_audio)
