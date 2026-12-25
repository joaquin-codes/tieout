"""Model providers. Gemini is the default; Anthropic is one flag away."""

from __future__ import annotations

from tieout.providers.anthropic import AnthropicProvider
from tieout.providers.base import Provider, ProviderError, ToolResult, ToolSpec, Usage
from tieout.providers.gemini import GeminiProvider
from tieout.providers.replay import RecordingProvider, ReplayProvider

DEFAULT_MODELS = {"gemini": "gemini-flash-latest", "anthropic": "claude-sonnet-5-5"}
KEY_NAMES = {"gemini": "GEMINI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}


def make_provider(name: str, model: str | None, env: dict[str, str]) -> Provider:
    name = name.lower()
    if name not in DEFAULT_MODELS:
        raise ProviderError(f"Unknown provider {name!r}. Use one of: {', '.join(DEFAULT_MODELS)}.")
    model = model or DEFAULT_MODELS[name]
    key = env.get(KEY_NAMES[name], "")
    if name == "gemini":
        return GeminiProvider(key, model)
    return AnthropicProvider(key, model)


__all__ = [
    "DEFAULT_MODELS",
    "KEY_NAMES",
    "AnthropicProvider",
    "GeminiProvider",
    "Provider",
    "ProviderError",
    "RecordingProvider",
    "ReplayProvider",
    "ToolResult",
    "ToolSpec",
    "Usage",
    "make_provider",
]
