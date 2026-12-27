"""Local video-editing engine (ffmpeg + faster-whisper) and GUI editor handoff.

This module gives cloneskydive real video skills in addition to generic desktop
clicking: exact cuts, silence/retake removal, subtitles, titles, and MP4 export,
all performed locally on the user's machine.
"""

from .audio import compute_keep_ranges, detect_silences, parse_silencedetect, plan_silence_cleanup
from .base import Caption, DetectedSilence, EditPlan, TimeRange, TranscriptSegment, VideoInfo
from .base import invert_ranges, merge_ranges
from .editor import build_render_command, export_clip, filter_escape, render_plan, write_srt
from .gui import desktop_goal_for_video_editor, launch_editor
from .probe import VideoToolError, find_tool, probe_video
from .skills import VIDEO_SKILLS, VideoSkill, get_skill
from .transcribe import build_captions, find_retake_ranges, prune_segments, transcribe_video

__all__ = [
    "TimeRange",
    "merge_ranges",
    "invert_ranges",
    "filter_escape",
    "Caption",
    "DetectedSilence",
    "TranscriptSegment",
    "VideoInfo",
    "EditPlan",
    "VideoToolError",
    "find_tool",
    "probe_video",
    "detect_silences",
    "parse_silencedetect",
    "plan_silence_cleanup",
    "compute_keep_ranges",
    "transcribe_video",
    "find_retake_ranges",
    "prune_segments",
    "build_captions",
    "write_srt",
    "build_render_command",
    "render_plan",
    "export_clip",
    "launch_editor",
    "desktop_goal_for_video_editor",
    "VideoSkill",
    "VIDEO_SKILLS",
    "get_skill",
]
