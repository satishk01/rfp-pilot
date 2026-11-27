"""PostgreSQL + pgvector backend (production). Lazy-imports psycopg so the
offline default never requires a database.

Table (created on first use):
  documents(doc_id PK, tenant, title, source_type, text, embedding vector, metadata jsonb)
Retrieval uses pgvector cosine distance (<=>), filtered by tenant.
"""
from __future__ import annotations

import json

from .base import ScoredDoc, StoredDoc, VectorStore


class PgVectorStore(VectorStore):
    name = "pgvector"

    def __init__(self, dsn: str, dim: int):
        try:
            import psycopg  # noqa: F401
        except ImportError as e:
            raise RuntimeError("psycopg not installed (pip install 'psycopg[binary]' pgvector)") from e
        import psycopg
        self._psycopg = psycopg
        self._dsn = dsn
        self._dim = dim
        self._init_schema()

    def _conn(self):
        return self._psycopg.connect(self._dsn)

    def _init_schema(self) -> None:
        with self._conn() as conn, conn.cursor() as cur:
            cur.execute("CREATE EXTENSION IF NOT EXISTS vector")
            cur.execute(f"""
                CREATE TABLE IF NOT EXISTS documents (
                    doc_id TEXT PRIMARY KEY,
                    tenant TEXT NOT NULL DEFAULT 'default',
                    title TEXT, source_type TEXT, text TEXT,
                    embedding vector({self._dim}),
                    metadata JSONB DEFAULT '{{}}'::jsonb
                )
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS idx_documents_tenant ON documents(tenant)")
            conn.commit()

    def upsert(self, doc: StoredDoc) -> None:
        with self._conn() as conn, conn.cursor() as cur:
            cur.execute("""
                INSERT INTO documents (doc_id, tenant, title, source_type, text, embedding, metadata)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (doc_id) DO UPDATE SET
                    title=EXCLUDED.title, source_type=EXCLUDED.source_type,
                    text=EXCLUDED.text, embedding=EXCLUDED.embedding, metadata=EXCLUDED.metadata
            """, (doc.doc_id, doc.tenant, doc.title, doc.source_type, doc.text,
                  str(doc.embedding), json.dumps(doc.metadata)))
            conn.commit()

    def search(self, query_vec: list[float], *, tenant: str = "default",
               top_k: int = 5) -> list[ScoredDoc]:
        with self._conn() as conn, conn.cursor() as cur:
            cur.execute("""
                SELECT doc_id, tenant, title, source_type, text, metadata,
                       1 - (embedding <=> %s::vector) AS score
                FROM documents WHERE tenant = %s
                ORDER BY embedding <=> %s::vector LIMIT %s
            """, (str(query_vec), tenant, str(query_vec), top_k))
            rows = cur.fetchall()
        out: list[ScoredDoc] = []
        for doc_id, tnt, title, stype, text, meta, score in rows:
            out.append(ScoredDoc(
                doc=StoredDoc(doc_id=doc_id, tenant=tnt, title=title, source_type=stype,
                              text=text, embedding=[], metadata=meta or {}),
                score=float(score),
            ))
        return out

    def count(self, tenant: str | None = None) -> int:
        with self._conn() as conn, conn.cursor() as cur:
            if tenant is None:
                cur.execute("SELECT COUNT(*) FROM documents")
            else:
                cur.execute("SELECT COUNT(*) FROM documents WHERE tenant=%s", (tenant,))
            return cur.fetchone()[0]

    def all(self, tenant: str | None = None) -> list[StoredDoc]:
        with self._conn() as conn, conn.cursor() as cur:
            if tenant is None:
                cur.execute("SELECT doc_id, tenant, title, source_type, text, metadata FROM documents")
            else:
                cur.execute("SELECT doc_id, tenant, title, source_type, text, metadata FROM documents WHERE tenant=%s", (tenant,))
            rows = cur.fetchall()
        return [StoredDoc(doc_id=r[0], tenant=r[1], title=r[2], source_type=r[3],
                          text=r[4], embedding=[], metadata=r[5] or {}) for r in rows]

    def delete(self, doc_id: str, tenant: str) -> bool:
        with self._conn() as conn, conn.cursor() as cur:
            cur.execute("DELETE FROM documents WHERE doc_id=%s AND tenant=%s",
                        (doc_id, tenant))
            deleted = cur.rowcount > 0
            conn.commit()
        return deleted
