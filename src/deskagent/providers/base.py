"""Provider contract shared by every model adapter."""

from __future__ import annotations

import base64
import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import httpx
from tenacity import AsyncRetrying, retry_if_exception_type, stop_after_attempt, wait_exponential

from ..capture.encode import EncodedFrame
from ..config import ProviderConfig
from ..schema import AgentTurn, parse_turn


class ProviderError(RuntimeError):
    """Raised for provider configuration, transport, or response failures."""


@dataclass
class AgentRequest:
    """Everything a provider needs to decide the next desktop actions."""

    frame: EncodedFrame
    system_prompt: str
    goal: str
    history: list[EncodedFrame] = field(default_factory=list)
    action_history: list[dict[str, Any]] = field(default_factory=list)
    turn: int = 0
    status: str = ""

    def context_text(self) -> str:
        lines = [f"Goal: {self.goal or '(continue observing and assist the user)'}", f"Step: {self.turn + 1}"]
        if self.status:
            lines.append(f"Current status: {self.status}")
        if self.action_history:
            recent = self.action_history[-6:]
            lines.append("Recent actions: " + json.dumps(recent, ensure_ascii=False, default=str))
        if self.history:
            lines.append(
                f"The most recent image is the current screen; {len(self.history)} earlier "
                "thumbnail(s) follow for temporal context."
            )
        lines.append(
            "Return one JSON object with an 'actions' array using the 0-1000 coordinate grid."
        )
        return "\n".join(lines)


class LLMProvider(ABC):
    """Bring-your-own-model interface: implement ``decide`` to add a provider."""

    name: str = "base"

    def __init__(self, config: ProviderConfig, api_key: str = "") -> None:
        self.config = config
        self.api_key = api_key
        self._client: httpx.AsyncClient | None = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(timeout=self.config.timeout_s)
        return self._client

    async def close(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()

    @abstractmethod
    async def decide(self, request: AgentRequest) -> AgentTurn:
        """Return strictly validated actions for the current screen."""

    async def _post_json(
        self, url: str, payload: dict[str, Any], headers: dict[str, str]
    ) -> dict[str, Any]:
        client = self._get_client()
        # Retry only transient network errors; propagate 4xx immediately.
        async for attempt in AsyncRetrying(
            stop=stop_after_attempt(3),
            wait=wait_exponential(multiplier=0.5, min=0.5, max=4),
            retry=retry_if_exception_type(httpx.TransportError),
            reraise=True,
        ):
            with attempt:
                try:
                    response = await client.post(url, json=payload, headers=headers)
                except httpx.TransportError:
                    raise
                if response.status_code >= 400:
                    snippet = response.text[:500]
                    raise ProviderError(
                        f"{self.name} HTTP {response.status_code} from {url}: {snippet}"
                    )
                try:
                    data = response.json()
                except ValueError as exc:
                    raise ProviderError(f"{self.name} returned non-JSON body") from exc
                if not isinstance(data, dict):
                    raise ProviderError(f"{self.name} response root must be an object")
                return data
        raise ProviderError(f"{self.name} request failed")

    @staticmethod
    def _b64(frame: EncodedFrame) -> str:
        return base64.b64encode(frame.data).decode("ascii")

    @staticmethod
    def _data_url(frame: EncodedFrame) -> str:
        return f"data:{frame.mime};base64,{LLMProvider._b64(frame)}"

    @staticmethod
    def _result(data: Any) -> AgentTurn:
        try:
            return parse_turn(data)
        except ValueError as exc:
            raise ProviderError(str(exc)) from exc
