"""Vector store abstraction — pluggable retrieval backends.

The service depends only on this Protocol, so the backend (in-memory, pgvector,
OpenSearch) is a config choice. Documents are stored with their embedding and
metadata (tenant, source type) so retrieval can filter per tenant.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable


@dataclass
class StoredDoc:
    doc_id: str
    title: str
    source_type: str
    text: str
    embedding: list[float]
    tenant: str = "default"
    metadata: dict = field(default_factory=dict)


@dataclass
class ScoredDoc:
    doc: StoredDoc
    score: float  # cosine similarity in [-1, 1], higher is more relevant


@runtime_checkable
class VectorStore(Protocol):
    name: str

    def upsert(self, doc: StoredDoc) -> None:
        ...

    def search(self, query_vec: list[float], *, tenant: str = "default",
               top_k: int = 5) -> list[ScoredDoc]:
        ...

    def count(self, tenant: str | None = None) -> int:
        ...

    def all(self, tenant: str | None = None) -> list[StoredDoc]:
        ...

    def delete(self, doc_id: str, tenant: str) -> bool:
        """Delete a document owned by `tenant`. Returns True if it existed."""
        ...
