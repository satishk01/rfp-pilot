"""Real vendor adapters: Bedrock, OpenAI, Anthropic, Ollama/vLLM (OpenAI-compatible).

Design rules every adapter follows:
  - Lazy import: the SDK is imported inside __init__, so the platform runs with
    the local providers even when none of these SDKs are installed.
  - Fail loud, fail clear: if selected without its SDK/credentials, raise a
    ProviderError naming exactly what's missing.
  - Declare data_boundary honestly: self-hosted (Ollama/vLLM) is "private";
    hosted SaaS APIs are "external". The governance layer enforces per-tenant
    policy against this flag.

None of these are exercised in the offline default path; they activate only when
config selects them AND their dependency/credentials are present.
"""
from __future__ import annotations

import os
import time

from .base import Completion, ProviderError


# --------------------------------------------------------------------------- #
# AWS Bedrock (hosted; aligns with Stellantis' AWS-preferred posture)
# --------------------------------------------------------------------------- #
class BedrockLLMProvider:
    name = "bedrock"
    data_boundary = "external"  # in-VPC via PrivateLink, but still a managed service

    def __init__(self, model: str = "anthropic.claude-3-5-sonnet-20240620-v1:0",
                 region: str | None = None):
        self.model = model
        try:
            import boto3  # noqa: F401
        except ImportError as e:
            raise ProviderError(self.name, "boto3 not installed (pip install boto3)") from e
        import boto3
        self._client = boto3.client("bedrock-runtime", region_name=region or os.getenv("AWS_REGION", "us-east-1"))

    def generate(self, system: str, prompt: str, *, temperature: float = 0.0,
                 max_tokens: int = 512) -> Completion:
        import json
        start = time.perf_counter()
        body = {
            "anthropic_version": "bedrock-2023-05-31",
            "system": system,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        try:
            resp = self._client.invoke_model(modelId=self.model, body=json.dumps(body))
            payload = json.loads(resp["body"].read())
            text = payload["content"][0]["text"]
            usage = payload.get("usage", {})
        except Exception as e:  # noqa: BLE001
            raise ProviderError(self.name, str(e)) from e
        return Completion(
            text=text, provider=self.name, model=self.model,
            prompt_tokens=usage.get("input_tokens"),
            completion_tokens=usage.get("output_tokens"),
            latency_ms=(time.perf_counter() - start) * 1000.0,
        )


# --------------------------------------------------------------------------- #
# OpenAI / Azure OpenAI (hosted)
# --------------------------------------------------------------------------- #
class OpenAILLMProvider:
    name = "openai"
    data_boundary = "external"

    def __init__(self, model: str = "gpt-4o-mini", base_url: str | None = None):
        self.model = model
        try:
            from openai import OpenAI
        except ImportError as e:
            raise ProviderError(self.name, "openai not installed (pip install openai)") from e
        key = os.getenv("OPENAI_API_KEY")
        if not key and not base_url:
            raise ProviderError(self.name, "OPENAI_API_KEY not set")
        self._client = OpenAI(api_key=key, base_url=base_url)

    def generate(self, system: str, prompt: str, *, temperature: float = 0.0,
                 max_tokens: int = 512) -> Completion:
        start = time.perf_counter()
        try:
            resp = self._client.chat.completions.create(
                model=self.model,
                messages=[{"role": "system", "content": system},
                          {"role": "user", "content": prompt}],
                temperature=temperature, max_tokens=max_tokens,
            )
        except Exception as e:  # noqa: BLE001
            raise ProviderError(self.name, str(e)) from e
        usage = resp.usage
        return Completion(
            text=resp.choices[0].message.content or "",
            provider=self.name, model=self.model,
            prompt_tokens=getattr(usage, "prompt_tokens", None),
            completion_tokens=getattr(usage, "completion_tokens", None),
            latency_ms=(time.perf_counter() - start) * 1000.0,
        )


class OpenAIEmbeddingProvider:
    name = "openai-embed"
    data_boundary = "external"

    def __init__(self, model: str | None = None, dim: int | None = None,
                 base_url: str | None = None):
        self.model = model or os.getenv("EMBEDDING_MODEL") or "text-embedding-3-small"
        base_url = base_url or os.getenv("EMBEDDING_BASE_URL") or None
        self.dim = dim or int(os.getenv("EMBEDDING_DIM", "0")) or 1536
        try:
            from openai import OpenAI
        except ImportError as e:
            raise ProviderError(self.name, "openai not installed") from e
        key = os.getenv("OPENAI_API_KEY")
        if not key and not base_url:
            raise ProviderError(self.name, "OPENAI_API_KEY not set")
        self._client = OpenAI(api_key=key, base_url=base_url)

    def embed(self, texts: list[str]) -> list[list[float]]:
        try:
            resp = self._client.embeddings.create(model=self.model, input=texts)
        except Exception as e:  # noqa: BLE001
            raise ProviderError(self.name, str(e)) from e
        return [d.embedding for d in resp.data]


class SelfHostedEmbeddingProvider(OpenAIEmbeddingProvider):
    """Embeddings from a self-hosted OpenAI-compatible endpoint (Ollama, vLLM,
    TEI, llama.cpp server). data_boundary is "private" — vectors never leave
    the deployment boundary. Pair with `ollama pull nomic-embed-text` for a
    genuinely semantic local embedder.
    """
    name = "self-hosted-embed"
    data_boundary = "private"

    def __init__(self, model: str | None = None, base_url: str | None = None,
                 dim: int | None = None):
        base_url = (base_url or os.getenv("EMBEDDING_BASE_URL")
                    or os.getenv("SELF_HOSTED_BASE_URL")
                    or "http://localhost:11434/v1")
        os.environ.setdefault("OPENAI_API_KEY", "sk-local-not-used")
        super().__init__(model=model or os.getenv("EMBEDDING_MODEL")
                         or "nomic-embed-text",
                         dim=dim or int(os.getenv("EMBEDDING_DIM", "0")) or 768,
                         base_url=base_url)
        self.name = "self-hosted-embed"
        self.data_boundary = "private"


# --------------------------------------------------------------------------- #
# Anthropic (hosted)
# --------------------------------------------------------------------------- #
class AnthropicLLMProvider:
    name = "anthropic"
    data_boundary = "external"

    def __init__(self, model: str = "claude-3-5-sonnet-latest"):
        self.model = model
        try:
            import anthropic
        except ImportError as e:
            raise ProviderError(self.name, "anthropic not installed (pip install anthropic)") from e
        key = os.getenv("ANTHROPIC_API_KEY")
        if not key:
            raise ProviderError(self.name, "ANTHROPIC_API_KEY not set")
        self._client = anthropic.Anthropic(api_key=key)

    def generate(self, system: str, prompt: str, *, temperature: float = 0.0,
                 max_tokens: int = 512) -> Completion:
        start = time.perf_counter()
        try:
            resp = self._client.messages.create(
                model=self.model, system=system, max_tokens=max_tokens,
                temperature=temperature,
                messages=[{"role": "user", "content": prompt}],
            )
        except Exception as e:  # noqa: BLE001
            raise ProviderError(self.name, str(e)) from e
        return Completion(
            text=resp.content[0].text, provider=self.name, model=self.model,
            prompt_tokens=resp.usage.input_tokens,
            completion_tokens=resp.usage.output_tokens,
            latency_ms=(time.perf_counter() - start) * 1000.0,
        )


# --------------------------------------------------------------------------- #
# Ollama / vLLM — self-hosted, OpenAI-compatible (data stays PRIVATE)
# --------------------------------------------------------------------------- #
class SelfHostedLLMProvider(OpenAILLMProvider):
    """Self-hosted model behind an OpenAI-compatible endpoint (Ollama, vLLM, TGI).

    data_boundary is "private": the whole point for regulated clients who cannot
    let discovery content leave their boundary.
    """
    name = "self-hosted"
    data_boundary = "private"

    def __init__(self, model: str = "llama3.1", base_url: str | None = None):
        base_url = base_url or os.getenv("SELF_HOSTED_BASE_URL", "http://localhost:11434/v1")
        # Local servers accept any key; pass a dummy so the SDK initializes.
        os.environ.setdefault("OPENAI_API_KEY", "sk-local-not-used")
        super().__init__(model=model, base_url=base_url)
        self.name = "self-hosted"
        self.data_boundary = "private"
