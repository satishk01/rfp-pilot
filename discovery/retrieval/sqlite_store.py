"""SQLite vector store — persistent, single-file, zero-dependency backend.

The local-production fallback when Postgres isn't available but `memory`
(volatility) isn't acceptable. Runs anywhere Python runs — no server, no new
packages (stdlib `sqlite3` only).

Quality: scoring is *exact* cosine over the tenant's vectors — the same math as
the in-memory store and pgvector's `<=>` at full recall (no ANN approximation).
Retrieval quality is governed by the embedding model, not the index; this
backend trades nothing away for corpora up to ~100k chunks.

Embeddings are stored packed as float32 blobs (4 bytes/dim → 1 KB for a
256-dim vector) so the file stays compact and loads fast.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from array import array

from .base import ScoredDoc, StoredDoc, VectorStore
from .memory import cosine


def _pack(vec: list[float]) -> bytes:
    return array("f", vec).tobytes()


def _unpack(blob: bytes) -> list[float]:
    a = array("f")
    a.frombytes(blob)
    return a.tolist()


class SQLiteVectorStore(VectorStore):
    name = "sqlite"

    def __init__(self, path: str = "discovery.db"):
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("""
            CREATE TABLE IF NOT EXISTS documents (
                doc_id TEXT PRIMARY KEY,
                tenant TEXT NOT NULL DEFAULT 'default',
                title TEXT, source_type TEXT, text TEXT,
                embedding BLOB,
                metadata TEXT DEFAULT '{}'
            )
        """)
        self._conn.execute("CREATE INDEX IF NOT EXISTS idx_documents_tenant ON documents(tenant)")
        self._conn.commit()

    def upsert(self, doc: StoredDoc) -> None:
        with self._lock:
            self._conn.execute("""
                INSERT OR REPLACE INTO documents
                (doc_id, tenant, title, source_type, text, embedding, metadata)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (doc.doc_id, doc.tenant, doc.title, doc.source_type, doc.text,
                  _pack(doc.embedding), json.dumps(doc.metadata)))
            self._conn.commit()

    def search(self, query_vec: list[float], *, tenant: str = "default",
               top_k: int = 5) -> list[ScoredDoc]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT doc_id, tenant, title, source_type, text, metadata, embedding "
                "FROM documents WHERE tenant = ?", (tenant,)).fetchall()
        scored = [
            ScoredDoc(
                doc=StoredDoc(doc_id=r[0], tenant=r[1], title=r[2], source_type=r[3],
                              text=r[4], embedding=[], metadata=json.loads(r[5] or "{}")),
                score=cosine(query_vec, _unpack(r[6])),
            )
            for r in rows
        ]
        scored.sort(key=lambda s: s.score, reverse=True)
        return scored[:top_k]

    def count(self, tenant: str | None = None) -> int:
        with self._lock:
            if tenant is None:
                row = self._conn.execute("SELECT COUNT(*) FROM documents").fetchone()
            else:
                row = self._conn.execute(
                    "SELECT COUNT(*) FROM documents WHERE tenant = ?", (tenant,)).fetchone()
        return row[0]

    def all(self, tenant: str | None = None) -> list[StoredDoc]:
        with self._lock:
            if tenant is None:
                rows = self._conn.execute(
                    "SELECT doc_id, tenant, title, source_type, text, metadata FROM documents"
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT doc_id, tenant, title, source_type, text, metadata "
                    "FROM documents WHERE tenant = ?", (tenant,)).fetchall()
        return [StoredDoc(doc_id=r[0], tenant=r[1], title=r[2], source_type=r[3],
                          text=r[4], embedding=[], metadata=json.loads(r[5] or "{}"))
                for r in rows]

    def delete(self, doc_id: str, tenant: str) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM documents WHERE doc_id = ? AND tenant = ?", (doc_id, tenant))
            self._conn.commit()
            return cur.rowcount > 0
