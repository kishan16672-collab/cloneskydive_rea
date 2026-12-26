"""Logging setup (stdout + optional debug file). Never logs frame contents."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from .config import DebugConfig


def configure_logging(debug: DebugConfig) -> logging.Logger:
    logger = logging.getLogger("deskagent")
    logger.setLevel(getattr(logging, debug.log_level))
    logger.handlers.clear()
    logger.propagate = False

    stream = logging.StreamHandler(sys.stderr)
    stream.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    logger.addHandler(stream)

    if debug.enabled:
        debug.directory.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(debug.directory / "deskagent.log", encoding="utf-8")
        file_handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
        )
        logger.addHandler(file_handler)
    return logger
