"""Provider registry — config-driven selection, the only place a vendor is chosen.

`build_llm(name)` / `build_embedding(name)` return a ready provider instance.
Names come from config/env, so changing vendor is a config change. Real vendor
adapters are constructed lazily, so an unselected vendor with no SDK installed
never breaks startup.
"""
from __future__ import annotations

from .base import EmbeddingProvider, LLMProvider, ProviderError
from .local import ExtractiveLLMProvider, HashingEmbeddingProvider

# name -> zero-arg factory (lazy; real SDKs imported only when the factory runs)
_LLM_FACTORIES: dict[str, callable] = {
    "local-extractive": lambda: ExtractiveLLMProvider(),
    "bedrock": lambda: _lazy("vendors", "BedrockLLMProvider"),
    "openai": lambda: _lazy("vendors", "OpenAILLMProvider"),
    "anthropic": lambda: _lazy("vendors", "AnthropicLLMProvider"),
    "self-hosted": lambda: _lazy("vendors", "SelfHostedLLMProvider"),
}

_EMBED_FACTORIES: dict[str, callable] = {
    "local-hashing": lambda: HashingEmbeddingProvider(),
    "openai-embed": lambda: _lazy("vendors", "OpenAIEmbeddingProvider"),
    "self-hosted-embed": lambda: _lazy("vendors", "SelfHostedEmbeddingProvider"),
}


def _lazy(module: str, cls: str):
    from importlib import import_module
    mod = import_module(f"discovery.providers.{module}")
    return getattr(mod, cls)()


def build_llm(name: str) -> LLMProvider:
    if name not in _LLM_FACTORIES:
        raise ProviderError("registry", f"Unknown LLM provider '{name}'. "
                            f"Available: {sorted(_LLM_FACTORIES)}")
    return _LLM_FACTORIES[name]()


def build_embedding(name: str) -> EmbeddingProvider:
    if name not in _EMBED_FACTORIES:
        raise ProviderError("registry", f"Unknown embedding provider '{name}'. "
                            f"Available: {sorted(_EMBED_FACTORIES)}")
    return _EMBED_FACTORIES[name]()


def available_llms() -> list[str]:
    return sorted(_LLM_FACTORIES)


def available_embeddings() -> list[str]:
    return sorted(_EMBED_FACTORIES)
