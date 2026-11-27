"""Configuration — everything selectable by env var, with safe offline defaults.

Nothing here requires a cloud account or key; the defaults run fully offline.
Point the *_PROVIDER / RETRIEVAL_BACKEND vars at real vendors for production.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _bool(v: str | None, default: bool) -> bool:
    if v is None:
        return default
    return v.strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class Settings:
    # Provider selection (see providers/registry.py for names)
    llm_provider: str = field(default_factory=lambda: os.getenv("LLM_PROVIDER", "local-extractive"))
    embedding_provider: str = field(default_factory=lambda: os.getenv("EMBEDDING_PROVIDER", "local-hashing"))

    # Retrieval backend (see retrieval/registry.py)
    retrieval_backend: str = field(default_factory=lambda: os.getenv("RETRIEVAL_BACKEND", "memory"))
    pg_dsn: str = field(default_factory=lambda: os.getenv("PG_DSN", ""))
    opensearch_hosts: str = field(default_factory=lambda: os.getenv("OPENSEARCH_HOSTS", ""))
    sqlite_path: str = field(default_factory=lambda: os.getenv("SQLITE_PATH", "discovery.db"))

    embedding_dim: int = field(default_factory=lambda: int(os.getenv("EMBEDDING_DIM", "256")))

    # Embedding endpoint override — point the "self-hosted-embed" provider (or
    # openai-embed) at an OpenAI-compatible server, e.g. Ollama's /v1 with
    # nomic-embed-text for genuinely semantic, fully-private embeddings.
    embedding_base_url: str = field(default_factory=lambda: os.getenv("EMBEDDING_BASE_URL", ""))
    embedding_model: str = field(default_factory=lambda: os.getenv("EMBEDDING_MODEL", ""))

    # Platform state (answer library, projects, artifacts, jobs). Empty =
    # in-memory; set to a file path (e.g. data/rfpilot-state.db) for persistence.
    state_path: str = field(default_factory=lambda: os.getenv("STATE_PATH", ""))

    # Grounding governance
    grounding_threshold: float = field(default_factory=lambda: float(os.getenv("GROUNDING_THRESHOLD", "0.15")))
    top_k: int = field(default_factory=lambda: int(os.getenv("TOP_K", "5")))
    # Per-tenant data-boundary policy: if a tenant requires private boundary,
    # external providers are refused. Comma-separated list of tenants needing private.
    private_only_tenants: str = field(default_factory=lambda: os.getenv("PRIVATE_ONLY_TENANTS", ""))

    # Answer-library auto-fill: minimum similarity to reuse approved wording verbatim.
    autofill_threshold: float = field(default_factory=lambda: float(os.getenv("AUTOFILL_THRESHOLD", "0.55")))

    # Document intake chunking
    chunk_chars: int = field(default_factory=lambda: int(os.getenv("CHUNK_CHARS", "1200")))
    chunk_overlap: int = field(default_factory=lambda: int(os.getenv("CHUNK_OVERLAP", "150")))

    # Rate limiting: requests/minute per API key (0 = disabled).
    rate_limit_rpm: int = field(default_factory=lambda: int(os.getenv("RATE_LIMIT_RPM", "240")))

    # React SPA (ui/dist) — served under /app when the directory exists.
    ui_static_dir: str = field(default_factory=lambda: os.getenv("UI_STATIC_DIR", "ui/dist"))

    # CORS for the SPA dev server (vite on :5173). Comma-separated origins;
    # "*" is fine for dev — production serves the SPA same-origin under /app.
    cors_origins: str = field(default_factory=lambda: os.getenv("CORS_ORIGINS", "*"))

    # Auth: comma-separated "key:role:tenant" triples. Default is a dev key.
    api_keys: str = field(default_factory=lambda: os.getenv(
        "API_KEYS", "dev-key:admin:default"))
    auth_enabled: bool = field(default_factory=lambda: _bool(os.getenv("AUTH_ENABLED"), True))

    def retrieval_settings(self) -> dict:
        if self.retrieval_backend == "pgvector":
            return {"dsn": self.pg_dsn}
        if self.retrieval_backend == "opensearch":
            return {"hosts": [h.strip() for h in self.opensearch_hosts.split(",") if h.strip()]}
        if self.retrieval_backend == "sqlite":
            return {"path": self.sqlite_path}
        return {}

    def private_only(self) -> set[str]:
        return {t.strip() for t in self.private_only_tenants.split(",") if t.strip()}

    def cors(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings
