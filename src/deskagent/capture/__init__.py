"""Screen capture, change detection, and in-memory frame encoding."""

from .base import CaptureRegion, Frame, ScreenCapture
from .diff import DiffScore, FrameDiffer
from .encode import EncodedFrame, encode_frame
from .screen import MSSScreenCapture, MonitorInfo

__all__ = [
    "CaptureRegion",
    "Frame",
    "ScreenCapture",
    "MSSScreenCapture",
    "MonitorInfo",
    "FrameDiffer",
    "DiffScore",
    "EncodedFrame",
    "encode_frame",
]
