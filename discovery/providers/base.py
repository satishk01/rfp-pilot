"""Provider abstractions — the heart of the multi-vendor design.

Two capabilities are abstracted so the platform never binds to one vendor:

  - EmbeddingProvider: turns text into vectors (for retrieval).
  - LLMProvider: generates grounded answers from retrieved evidence.

Every adapter implements the same Protocol, so swapping OpenAI for Bedrock for a
self-hosted Ollama model is a config change, not a code change. Each provider
declares a `name` and whether it keeps data inside a private boundary
(`data_boundary`), which the governance layer uses to enforce policy per tenant.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable


class ProviderError(RuntimeError):
    """Raised when a provider call fails. Carries the provider name for audit."""

    def __init__(self, provider: str, message: str):
        super().__init__(f"[{provider}] {message}")
        self.provider = provider
        self.message = message


@dataclass
class Completion:
    """Result of an LLM generation call."""
    text: str
    provider: str
    model: str
    # Token/latency accounting for cost governance (adapters fill what they can).
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    latency_ms: float | None = None
    metadata: dict = field(default_factory=dict)


@runtime_checkable
class EmbeddingProvider(Protocol):
    name: str
    data_boundary: str  # "private" (stays in-boundary) | "external" (leaves to a SaaS API)
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Return one vector per input text. Must be deterministic for a given input."""
        ...


@runtime_checkable
class LLMProvider(Protocol):
    name: str
    data_boundary: str  # "private" | "external"
    model: str

    def generate(self, system: str, prompt: str, *, temperature: float = 0.0,
                 max_tokens: int = 512) -> Completion:
        """Generate a completion. temperature=0 by default for reproducible, grounded output."""
        ...
