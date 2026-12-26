"""Ollama local model adapter (/api/chat with tools or JSON-schema format)."""

from __future__ import annotations

import json
from typing import Any

from ..schema import tool_definition, tool_parameters
from .base import AgentRequest, AgentTurn, LLMProvider, ProviderError


class OllamaProvider(LLMProvider):
    name = "ollama"

    def _endpoint(self) -> str:
        base = self.config.base_url.rstrip("/")
        if base.endswith("/api/chat"):
            return base
        return f"{base}/api/chat"

    def _headers(self) -> dict[str, str]:
        return {"Content-Type": "application/json", **self.config.extra_headers}

    async def decide(self, request: AgentRequest) -> AgentTurn:
        images = [self._b64(request.frame)] + [
            self._b64(frame) for frame in reversed(request.history)
        ]
        payload: dict[str, Any] = {
            "model": self.config.model,
            "stream": False,
            "messages": [
                {"role": "system", "content": request.system_prompt},
                {
                    "role": "user",
                    "content": request.context_text(),
                    "images": images,
                },
            ],
            "options": {"temperature": 0.1, "num_predict": self.config.max_tokens},
        }
        if self.config.use_json_schema_fallback:
            payload["format"] = tool_parameters()
        else:
            tool = tool_definition()
            payload["tools"] = [{"type": "function", "function": tool}]

        data = await self._post_json(self._endpoint(), payload, self._headers())
        message = data.get("message") or {}
        for call in message.get("tool_calls") or []:
            func = call.get("function") or {}
            args = func.get("arguments")
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError as exc:
                    raise ProviderError(f"{self.name} invalid tool arguments: {exc}") from exc
            if isinstance(args, dict):
                return self._result(args)
        content = message.get("content")
        if isinstance(content, str) and content.strip():
            return self._result(content)
        raise ProviderError(f"{self.name} response contained neither tool_calls nor content")
