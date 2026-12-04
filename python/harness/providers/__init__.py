"""Provider factory: turn a string like "ollama:qwen3.5:9b" into a Provider.

Spec format is "<provider>:<model>". Only the FIRST colon splits, because
Ollama model tags contain colons themselves (qwen3.5:9b).

    claude-cli:sonnet                 Claude Pro subscription via `claude -p`  (tier 1)
    ollama:qwen3.5:9b                 local model, free, private               (tier 2)
    gemini:gemini-3.8-flash           Gemini API free tier                     (tier 2)
    openrouter:openrouter/free        OpenRouter's free-model router           (tier 2)
    groq:openai/gpt-oss-120b          Groq free tier                           (tier 2)
    anthropic:claude-haiku-5-5        Claude API, pay per token                (tier 3)
    deepseek:deepseek-flash           DeepSeek API, pay per token              (tier 3)
    ollama-anthropic:qwen3.5:9b       Ollama through its Anthropic-compatible endpoint
    fake                              scripted test model

Model names and free tiers change often. Check each provider's model list
before trusting the examples above (chapter 10 tells you where).
"""

from __future__ import annotations

from .anthropic_api import AnthropicProvider
from .base import ModelResponse, Provider, ProviderError, Usage
from .claude_cli import ClaudeCLIProvider
from .fake import FakeProvider
from .openai_compat import OpenAICompatProvider
from .router import FallbackProvider

# name -> (adapter kind, base_url, env var holding the key)
PRESETS: dict[str, tuple[str, str, str | None]] = {
    "anthropic": ("anthropic", "https://api.anthropic.com", "ANTHROPIC_API_KEY"),
    "ollama-anthropic": ("anthropic", "http://localhost:11434", None),
    "ollama": ("openai", "http://localhost:11434/v1", None),
    "lmstudio": ("openai", "http://localhost:1234/v1", None),
    "openrouter": ("openai", "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    "gemini": ("openai", "https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY"),
    "groq": ("openai", "https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    "deepseek": ("openai", "https://api.deepseek.com", "DEEPSEEK_API_KEY"),
}


def get_provider(spec: str) -> Provider:
    """Build a provider from "name:model". Comma-separate specs for a fallback chain."""
    if "," in spec:
        return FallbackProvider([get_provider(s.strip()) for s in spec.split(",") if s.strip()])
    if spec == "fake":
        return FakeProvider()
    name, _, model = spec.partition(":")
    if name == "claude-cli":
        return ClaudeCLIProvider(model or "sonnet")
    if name not in PRESETS:
        raise ValueError(f"unknown provider {name!r}; choose from {sorted(PRESETS) + ['claude-cli', 'fake']}")
    if not model:
        raise ValueError(f"missing model: use {name}:<model-name>")
    kind, base_url, key_env = PRESETS[name]
    if kind == "anthropic":
        import os

        key = os.environ.get(key_env, "") if key_env else "ollama"  # local servers ignore the key
        return AnthropicProvider(model, api_key=key, base_url=base_url)
    p = OpenAICompatProvider(model, base_url=base_url, api_key_env=key_env, name=name)
    if name == "openrouter":
        # Optional attribution headers OpenRouter shows on its leaderboard.
        p.extra_headers = {"X-Title": "agent-harness-course"}
    return p


__all__ = [
    "AnthropicProvider",
    "ClaudeCLIProvider",
    "FakeProvider",
    "FallbackProvider",
    "ModelResponse",
    "OpenAICompatProvider",
    "Provider",
    "ProviderError",
    "Usage",
    "get_provider",
    "PRESETS",
]
