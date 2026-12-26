"""Factory mapping config provider names to concrete adapters."""

from __future__ import annotations

from ..config import AppConfig
from .anthropic import AnthropicProvider
from .base import LLMProvider, ProviderError
from .gemini import GeminiProvider
from .ollama import OllamaProvider
from .openai_compat import OpenAICompatibleProvider

PROVIDER_NAMES: tuple[str, ...] = ("openai_compat", "anthropic", "gemini", "ollama")


def create_provider(config: AppConfig) -> LLMProvider:
    cfg = config.provider_config()
    api_key = config.api_key()
    if config.provider != "ollama" and not api_key:
        raise ProviderError(
            f"Missing API key for provider '{config.provider}': set {cfg.api_key_env} in your environment or .env"
        )
    adapters: dict[str, type[LLMProvider]] = {
        "openai_compat": OpenAICompatibleProvider,
        "anthropic": AnthropicProvider,
        "gemini": GeminiProvider,
        "ollama": OllamaProvider,
    }
    return adapters[config.provider](cfg, api_key=api_key)
