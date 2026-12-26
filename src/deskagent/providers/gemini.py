"""Google Gemini generateContent adapter using structured JSON output."""

from __future__ import annotations

import json
from typing import Any

from ..schema import tool_parameters
from .base import AgentRequest, AgentTurn, LLMProvider, ProviderError

_GEMINI_TYPES = {
    "object": "OBJECT",
    "array": "ARRAY",
    "string": "STRING",
    "integer": "INTEGER",
    "number": "NUMBER",
    "boolean": "BOOLEAN",
}


def to_gemini_schema(node: dict[str, Any]) -> dict[str, Any]:
    """Translate a JSON Schema subset into Gemini's ``Schema`` object."""
    if "anyOf" in node:
        variants = [to_gemini_schema(v) for v in node["anyOf"]]
        return {"anyOf": variants}
    out: dict[str, Any] = {}
    if "type" in node and node["type"] in _GEMINI_TYPES:
        out["type"] = _GEMINI_TYPES[node["type"]]
    if "description" in node:
        out["description"] = node["description"]
    if "enum" in node:
        out["enum"] = node["enum"]
    if "properties" in node:
        out["properties"] = {k: to_gemini_schema(v) for k, v in node["properties"].items()}
    if "required" in node:
        out["required"] = node["required"]
    if "items" in node:
        out["items"] = to_gemini_schema(node["items"])
    return out


class GeminiProvider(LLMProvider):
    name = "gemini"

    def _endpoint(self) -> str:
        base = self.config.base_url.rstrip("/")
        return f"{base}/models/{self.config.model}:generateContent"

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", **self.config.extra_headers}
        if self.api_key:
            headers["x-goog-api-key"] = self.api_key
        return headers

    async def decide(self, request: AgentRequest) -> AgentTurn:
        parts: list[dict[str, Any]] = [{"text": request.context_text()}]
        for frame in [request.frame, *reversed(request.history)]:
            parts.append(
                {
                    "inline_data": {
                        "mime_type": frame.mime,
                        "data": self._b64(frame),
                    }
                }
            )
        payload: dict[str, Any] = {
            "system_instruction": {"parts": [{"text": request.system_prompt}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "temperature": 0.1,
                "maxOutputTokens": self.config.max_tokens,
                "responseMimeType": "application/json",
                "responseSchema": to_gemini_schema(tool_parameters()),
            },
        }
        data = await self._post_json(self._endpoint(), payload, self._headers())
        candidates = data.get("candidates") or []
        if not candidates:
            raise ProviderError(f"{self.name} returned no candidates")
        parts_out = (candidates[0].get("content") or {}).get("parts") or []
        for part in parts_out:
            call = part.get("functionCall")
            if call and isinstance(call.get("args"), dict):
                return self._result(call["args"])
            text = part.get("text")
            if isinstance(text, str) and text.strip():
                try:
                    return self._result(json.loads(text))
                except json.JSONDecodeError as exc:
                    raise ProviderError(f"{self.name} returned non-JSON text: {exc}") from exc
        raise ProviderError(f"{self.name} response contained no usable parts")
