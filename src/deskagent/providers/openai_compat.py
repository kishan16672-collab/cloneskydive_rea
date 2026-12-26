"""OpenAI-compatible Chat Completions adapter.

Works with OpenAI, Groq, OpenRouter, vLLM, LM Studio, OmniRoute, Azure-compatible
gateways, and Ollama's /v1 endpoint (set base_url accordingly).
"""

from __future__ import annotations

import json
from typing import Any

from ..schema import tool_definition, tool_parameters
from .base import AgentRequest, AgentTurn, LLMProvider, ProviderError


class OpenAICompatibleProvider(LLMProvider):
    name = "openai_compat"

    def _endpoint(self) -> str:
        base = self.config.base_url.rstrip("/")
        if base.endswith("/chat/completions"):
            return base
        return f"{base}/chat/completions"

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", **self.config.extra_headers}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    async def decide(self, request: AgentRequest) -> AgentTurn:
        # Newest frame first in the user message; earlier frames provide context.
        images = [self._data_url(request.frame)] + [
            self._data_url(frame) for frame in reversed(request.history)
        ]
        content: list[dict[str, Any]] = [{"type": "text", "text": request.context_text()}]
        content.extend({"type": "image_url", "image_url": {"url": url}} for url in images)

        system = request.system_prompt
        payload: dict[str, Any] = {
            "model": self.config.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": content},
            ],
            "temperature": 0.1,
            "max_tokens": self.config.max_tokens,
        }

        if self.config.use_json_schema_fallback:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "desktop_agent_turn",
                    "schema": tool_parameters(),
                    "strict": True,
                },
            }
        else:
            payload["tools"] = [{"type": "function", "function": tool_definition()}]
            payload["tool_choice"] = {"type": "function", "function": {"name": "submit_actions"}}

        data = await self._post_json(self._endpoint(), payload, self._headers())
        choices = data.get("choices") or []
        if not choices:
            raise ProviderError(f"{self.name} returned no choices")
        message = choices[0].get("message") or {}

        tool_calls = message.get("tool_calls") or []
        if tool_calls:
            func = (tool_calls[0].get("function") or {})
            args = func.get("arguments")
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError as exc:
                    raise ProviderError(f"{self.name} returned invalid tool arguments: {exc}") from exc
            if args is not None:
                return self._result(args)

        text = message.get("content")
        if isinstance(text, str) and text.strip():
            return self._result(text)
        raise ProviderError(f"{self.name} response contained neither tool_calls nor content")
