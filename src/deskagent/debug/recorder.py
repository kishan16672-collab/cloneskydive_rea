"""Debug-only frame and trace persistence.

By default deskagent keeps every screen capture in memory and writes nothing to
disk. Recording only happens when ``debug.enabled`` is true AND the specific
``save_frames`` / ``save_trace`` flags are enabled.
"""

from __future__ import annotations

import base64
import json
import logging
import threading
import time
from pathlib import Path
from typing import Any

from ..capture.encode import EncodedFrame
from ..config import DebugConfig

log = logging.getLogger("deskagent.debug")


class DebugRecorder:
    def __init__(self, config: DebugConfig) -> None:
        self.config = config
        self._lock = threading.Lock()
        self._session = time.strftime("%Y%m%d-%H%M%S")
        self.frames_dir = config.directory / "frames" / self._session
        self.trace_path = config.directory / "trace.jsonl"
        if config.enabled and (config.save_frames or config.save_trace):
            self.frames_dir.mkdir(parents=True, exist_ok=True)
            log.warning("Debug recording enabled; screen content may be written to %s", config.directory)

    @property
    def enabled(self) -> bool:
        return self.config.enabled

    def record_frame(self, frame: EncodedFrame, label: str = "frame") -> None:
        if not (self.config.enabled and self.config.save_frames):
            return
        ext = "webp" if frame.mime == "image/webp" else "jpg"
        filename = f"{label}-{time.time_ns()}.{ext}"
        with self._lock:
            (self.frames_dir / filename).write_bytes(frame.data)

    def record_event(self, event: dict[str, Any]) -> None:
        if not (self.config.enabled and self.config.save_trace):
            return
        line = json.dumps({"ts": time.time(), **event}, ensure_ascii=False, default=str)
        with self._lock:
            with self.trace_path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")

    @staticmethod
    def decode_frame(data_url: str) -> bytes:
        """Helper for offline inspection of recorded data URLs."""
        return base64.b64decode(data_url.split(",", 1)[-1])
