"""Anthropic Claude Messages API adapter."""

from __future__ import annotations

from typing import Any

from ..schema import tool_definition
from .base import AgentRequest, AgentTurn, LLMProvider, ProviderError


class AnthropicProvider(LLMProvider):
    name = "anthropic"

    def _endpoint(self) -> str:
        base = self.config.base_url.rstrip("/")
        if base.endswith("/v1/messages"):
            return base
        if base.endswith("/v1"):
            return f"{base}/messages"
        return f"{base}/v1/messages"

    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "anthropic-version": "2023-06-01",
            **self.config.extra_headers,
        }
        if self.api_key:
            headers["x-api-key"] = self.api_key
        return headers

    async def decide(self, request: AgentRequest) -> AgentTurn:
        blocks: list[dict[str, Any]] = [{"type": "text", "text": request.context_text()}]
        frames = [request.frame, *reversed(request.history)]
        for frame in frames:
            blocks.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": frame.mime,
                        "data": self._b64(frame),
                    },
                }
            )

        tool = tool_definition()
        payload: dict[str, Any] = {
            "model": self.config.model,
            "max_tokens": self.config.max_tokens,
            "system": request.system_prompt,
            "messages": [{"role": "user", "content": blocks}],
        }
        if not self.config.use_json_schema_fallback:
            payload["tools"] = [
                {
                    "name": tool["name"],
                    "description": tool["description"],
                    "input_schema": tool["parameters"],
                }
            ]
            payload["tool_choice"] = {"type": "any"}

        data = await self._post_json(self._endpoint(), payload, self._headers())
        content = data.get("content") or []
        for block in content:
            if block.get("type") == "tool_use" and isinstance(block.get("input"), dict):
                return self._result(block["input"])
        text = "\n".join(
            block.get("text", "") for block in content if block.get("type") == "text"
        ).strip()
        if text:
            return self._result(text)
        raise ProviderError(f"{self.name} returned no tool_use or text block")
