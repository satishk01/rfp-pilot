"""Retrieval backend registry — config-driven selection of the vector store."""
from __future__ import annotations

from .base import VectorStore
from .memory import InMemoryVectorStore


def build_store(name: str, *, dim: int, settings: dict | None = None) -> VectorStore:
    settings = settings or {}
    if name == "memory":
        return InMemoryVectorStore()
    if name == "sqlite":
        from .sqlite_store import SQLiteVectorStore
        return SQLiteVectorStore(path=settings.get("path", "discovery.db"))
    if name == "pgvector":
        from .pgvector_store import PgVectorStore
        return PgVectorStore(dsn=settings["dsn"], dim=dim)
    if name == "opensearch":
        from .opensearch_store import OpenSearchVectorStore
        return OpenSearchVectorStore(hosts=settings["hosts"], index=settings.get("index", "discovery"), dim=dim)
    raise ValueError(f"Unknown retrieval backend '{name}'. "
                     f"Available: memory, sqlite, pgvector, opensearch")


def available_backends() -> list[str]:
    return ["memory", "sqlite", "pgvector", "opensearch"]
