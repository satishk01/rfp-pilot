"""Offline, zero-dependency providers — the DEFAULT so the platform runs anywhere.

These implement the same Protocols as the real vendor adapters. They are
deterministic (temperature-free) so tests and demos are reproducible, and they
never leave the process boundary (data_boundary="private").

  - HashingEmbeddingProvider: a hashing-trick bag-of-words embedding. Not
    semantically rich, but real vectors with stable dimensionality — enough to
    exercise the full vector-retrieval path offline. Swap for a real embedding
    provider in production via config.

  - ExtractiveLLMProvider: a grounded "generator" that composes its answer
    strictly from the retrieved evidence passed in the prompt. It cannot
    hallucinate because it only extracts — which makes it a faithful stand-in
    for a grounding-enforced LLM and a safe default when no model is configured.
"""
from __future__ import annotations

import hashlib
import math
import re
import time

from .base import Completion, ProviderError

_TOKEN = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


class HashingEmbeddingProvider:
    """Hashing-trick embedder — upgraded from plain bag-of-words.

    Three feature families per text, blended by weight:
      - unigrams (w=1.0): token presence — the classic BoW signal
      - word bigrams (w=0.5): adjacent-token pairs — captures multi-word
        phrases like "single sign-on" / "data retention" that unigrams blur
      - character 4-grams (w=0.3): sub-word shingles — tolerant to morphology
        ("encrypt"/"encryption", "sign-on"/"signon") and mild rephrasing

    Still lexical (no true semantics) — for real paraphrase matching point
    EMBEDDING_PROVIDER at self-hosted-embed (Ollama nomic-embed-text) or
    openai-embed. But this default now ranks noticeably better offline.
    """
    name = "local-hashing"
    data_boundary = "private"

    def __init__(self, dim: int = 256):
        self.dim = dim

    def _add(self, vec: list[float], key: str, weight: float) -> None:
        h = int(hashlib.md5(key.encode()).hexdigest(), 16)
        sign = 1.0 if (h >> 8) & 1 else -1.0
        vec[h % self.dim] += sign * weight

    @staticmethod
    def _char_ngrams(tok: str, n: int = 4) -> list[str]:
        padded = f"^{tok}$"
        return [padded[i:i + n] for i in range(len(padded) - n + 1)]

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            vec = [0.0] * self.dim
            toks = _tokens(text)
            for tok in toks:
                self._add(vec, f"w:{tok}", 1.0)
                for gram in self._char_ngrams(tok):
                    self._add(vec, f"c:{gram}", 0.3)
            for a, b in zip(toks, toks[1:]):
                self._add(vec, f"b:{a} {b}", 0.5)
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            vectors.append([v / norm for v in vec])
        return vectors


class ExtractiveLLMProvider:
    name = "local-extractive"
    data_boundary = "private"
    model = "extractive-v1"

    def generate(self, system: str, prompt: str, *, temperature: float = 0.0,
                 max_tokens: int = 512) -> Completion:
        start = time.perf_counter()
        # The prompt carries evidence snippets between <evidence>...</evidence>.
        evidence = re.findall(r"<evidence>(.*?)</evidence>", prompt, flags=re.DOTALL)
        if not evidence:
            raise ProviderError(self.name, "No evidence block supplied; refusing to generate.")
        # Extractive synthesis: stitch the most informative evidence sentences.
        joined = " ".join(e.strip() for e in evidence)
        sentences = re.split(r"(?<=[.!?])\s+", joined)
        answer = " ".join(sentences[:3]).strip()
        text = f"[Grounded summary] {answer}"
        return Completion(
            text=text[: max_tokens * 4],
            provider=self.name,
            model=self.model,
            latency_ms=(time.perf_counter() - start) * 1000.0,
            metadata={"evidence_blocks": len(evidence)},
        )
