"""Handoff between the local video engine and the desktop GUI editor."""

from __future__ import annotations

import shlex
import subprocess
from pathlib import Path

from ..config import VideoConfig
from .probe import VideoToolError, find_tool


def launch_editor(video: str | Path | None = None, config: VideoConfig | None = None) -> subprocess.Popen:
    """Open the configured GUI video editor, optionally with a video file."""
    config = config or VideoConfig()
    command = config.editor_command.strip()
    if not command:
        raise VideoToolError(
            "No GUI editor configured. Set video.editor_command in config.yaml "
            "(e.g. 'C:\\Program Files\\CapCut\\CapCut.exe' or 'ffmpeg' equivalent)."
        )
    tokens = shlex.split(command, posix=False)
    executable = find_tool(tokens[0].strip('"'))
    args = [executable] + [t.strip('"') for t in tokens[1:]]
    if video is not None:
        path = Path(video).expanduser().resolve()
        if not path.is_file():
            raise VideoToolError(f"Video file not found: {path}")
        args.append(str(path))
    return subprocess.Popen(args)


def desktop_goal_for_video_editor(
    output: str | Path,
    title: str | None = None,
    editor_name: str = "your video editor",
) -> str:
    """Return a ready-to-use goal for the desktop agent's GUI-control loop."""
    path = Path(output).expanduser().resolve()
    parts = [
        f"Open the rendered video {path} in {editor_name}, review the beginning and end "
        "to confirm the edit looks right, then leave the editor ready for me to inspect. "
        "Do not overwrite the original file."
    ]
    if title:
        parts.append(f"The intended title is: {title}.")
    parts.append("If you see an error dialog, report it and stop with a 'done' action.")
    return " ".join(parts)
