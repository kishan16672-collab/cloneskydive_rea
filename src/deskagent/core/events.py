"""Minimal typed in-process event bus for status/logging subscribers."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Callable
from typing import Any


class EventBus:
    def __init__(self) -> None:
        self._handlers: dict[str, list[Callable[[Any], Any]]] = defaultdict(list)
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def subscribe(self, kind: str, handler: Callable[[Any], Any]) -> None:
        self._handlers[kind].append(handler)

    def publish(self, kind: str, payload: Any = None) -> None:
        for handler in list(self._handlers.get(kind, ())):
            try:
                result = handler(payload)
                if asyncio.iscoroutine(result) and self._loop is not None:
                    asyncio.run_coroutine_threadsafe(result, self._loop)
            except Exception:
                pass
