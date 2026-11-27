"""In-memory vector store — the offline DEFAULT backend.

Real cosine similarity over stored embeddings with per-tenant filtering. Exercises
the exact retrieval path the production backends use; only persistence/scale differ.
"""
from __future__ import annotations

import math

from .base import ScoredDoc, StoredDoc, VectorStore


def cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


class InMemoryVectorStore(VectorStore):
    name = "memory"

    def __init__(self):
        self._docs: dict[str, StoredDoc] = {}

    def upsert(self, doc: StoredDoc) -> None:
        self._docs[doc.doc_id] = doc

    def search(self, query_vec: list[float], *, tenant: str = "default",
               top_k: int = 5) -> list[ScoredDoc]:
        scored = [
            ScoredDoc(doc=d, score=cosine(query_vec, d.embedding))
            for d in self._docs.values() if d.tenant == tenant
        ]
        scored.sort(key=lambda s: s.score, reverse=True)
        return scored[:top_k]

    def count(self, tenant: str | None = None) -> int:
        if tenant is None:
            return len(self._docs)
        return sum(1 for d in self._docs.values() if d.tenant == tenant)

    def all(self, tenant: str | None = None) -> list[StoredDoc]:
        docs = list(self._docs.values())
        if tenant is not None:
            docs = [d for d in docs if d.tenant == tenant]
        return docs

    def delete(self, doc_id: str, tenant: str) -> bool:
        doc = self._docs.get(doc_id)
        if doc and doc.tenant == tenant:
            del self._docs[doc_id]
            return True
        return False
