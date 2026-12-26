import asyncio
import unittest
from unittest.mock import AsyncMock

from PIL import Image

from deskagent.capture.base import Frame
from deskagent.capture.encode import encode_frame
from deskagent.config import ProviderConfig
from deskagent.geometry import CaptureRegion
from deskagent.providers.anthropic import AnthropicProvider
from deskagent.providers.base import AgentRequest, ProviderError
from deskagent.providers.gemini import GeminiProvider, to_gemini_schema
from deskagent.providers.ollama import OllamaProvider
from deskagent.providers.openai_compat import OpenAICompatibleProvider, _strict_schema
from deskagent.schema import tool_parameters


def _request() -> AgentRequest:
    frame = Frame(image=Image.new("RGB", (64, 64), (30, 30, 30)), region=CaptureRegion(0, 0, 64, 64))
    return AgentRequest(
        frame=encode_frame(frame, scale=1.0, max_width=128, quality=60),
        system_prompt="You are a desktop assistant.",
        goal="Say hello",
    )


class ProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_openai_compat_tool_call(self) -> None:
        provider = OpenAICompatibleProvider(
            ProviderConfig(base_url="https://api.openai.com/v1/", api_key_env="K", model="gpt-4o"),
            api_key="secret",
        )
        provider._post_json = AsyncMock(  # type: ignore[method-assign]
            return_value={
                "choices": [
                    {
                        "message": {
                            "tool_calls": [
                                {"function": {"name": "submit_actions", "arguments": '{"actions": [{"type": "click", "x": 100, "y": 200}]}'}}
                            ]
                        }
                    }
                ]
            }
        )
        turn = await provider.decide(_request())
        self.assertEqual(turn.actions[0].type, "click")
        url, payload, headers = provider._post_json.call_args.args
        self.assertEqual(url, "https://api.openai.com/v1/chat/completions")
        self.assertEqual(headers["Authorization"], "Bearer secret")
        self.assertEqual(payload["tools"][0]["function"]["name"], "submit_actions")

    async def test_openai_compat_json_schema_fallback(self) -> None:
        provider = OpenAICompatibleProvider(
            ProviderConfig(base_url="http://localhost:1234/v1", model="local", use_json_schema_fallback=True)
        )
        provider._post_json = AsyncMock(  # type: ignore[method-assign]
            return_value={"choices": [{"message": {"content": '{"actions": [{"type": "wait", "duration_ms": 10}]}'}}]}
        )
        turn = await provider.decide(_request())
        self.assertEqual(turn.actions[0].type, "wait")
        _, payload, _ = provider._post_json.call_args.args
        self.assertEqual(payload["response_format"]["type"], "json_schema")
        self.assertTrue(payload["response_format"]["json_schema"]["strict"])
        self.assertNotIn("tools", payload)
        strict = payload["response_format"]["json_schema"]["schema"]
        self.assertEqual(set(strict["required"]), set(strict["properties"]))
        for branch in strict["properties"]["actions"]["items"]["anyOf"]:
            self.assertEqual(set(branch["required"]), set(branch["properties"]))
        self.assertEqual(len(_strict_schema(tool_parameters())["properties"]), 3)

    async def test_anthropic_tool_use(self) -> None:
        provider = AnthropicProvider(
            ProviderConfig(base_url="https://api.anthropic.com", api_key_env="K", model="claude-sonnet-4-5"),
            api_key="secret",
        )
        provider._post_json = AsyncMock(  # type: ignore[method-assign]
            return_value={
                "content": [
                    {"type": "text", "text": "I will click."},
                    {"type": "tool_use", "input": {"actions": [{"type": "type", "text": "hi"}]}},
                ]
            }
        )
        turn = await provider.decide(_request())
        self.assertEqual(turn.actions[0].type, "type")
        url, payload, headers = provider._post_json.call_args.args
        self.assertEqual(url, "https://api.anthropic.com/v1/messages")
        self.assertEqual(headers["x-api-key"], "secret")
        self.assertEqual(payload["tool_choice"], {"type": "any"})

    async def test_gemini_structured_json(self) -> None:
        provider = GeminiProvider(
            ProviderConfig(base_url="https://generativelanguage.googleapis.com/v1beta", model="gemini-2.5-flash"),
            api_key="secret",
        )
        provider._post_json = AsyncMock(  # type: ignore[method-assign]
            return_value={"candidates": [{"content": {"parts": [{"text": '{"actions": [{"type": "done"}]}'}]}}]}
        )
        turn = await provider.decide(_request())
        self.assertEqual(turn.actions[0].type, "done")
        url, payload, headers = provider._post_json.call_args.args
        self.assertEqual(url, "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent")
        self.assertEqual(headers["x-goog-api-key"], "secret")
        self.assertEqual(payload["generationConfig"]["responseMimeType"], "application/json")
        self.assertEqual(to_gemini_schema(tool_parameters())["type"], "OBJECT")

    async def test_ollama_tool_call(self) -> None:
        provider = OllamaProvider(
            ProviderConfig(base_url="http://127.0.0.1:11434", model="llava:latest")
        )
        provider._post_json = AsyncMock(  # type: ignore[method-assign]
            return_value={
                "message": {
                    "tool_calls": [{"function": {"arguments": {"actions": [{"type": "wait", "duration_ms": 5}]}}}]
                }
            }
        )
        turn = await provider.decide(_request())
        self.assertEqual(turn.actions[0].type, "wait")
        url, payload, _ = provider._post_json.call_args.args
        self.assertEqual(url, "http://127.0.0.1:11434/api/chat")
        self.assertEqual(len(payload["messages"][1]["images"]), 1)

    async def test_invalid_action_raises_provider_error(self) -> None:
        provider = OllamaProvider(ProviderConfig(base_url="http://127.0.0.1:11434", model="llava"))
        provider._post_json = AsyncMock(  # type: ignore[method-assign]
            return_value={"message": {"content": '{"actions": [{"type": "unknown"}]}'}}
        )
        with self.assertRaises(ProviderError):
            await provider.decide(_request())


if __name__ == "__main__":
    unittest.main()
