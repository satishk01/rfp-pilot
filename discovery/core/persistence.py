"""State persistence — SQLite-backed JSON tables for platform state.

The knowledge-base stores (answer library, projects, review artifacts) are the
long-lived assets of an RFP platform — they must survive restarts. This module
provides a tiny key→JSON-document table on top of stdlib sqlite3:

  - One file (`STATE_PATH`) holds every table; no server to run.
  - `state_path=""` selects an in-memory database — same code path, ephemeral
    (used by tests and the offline default).
  - Thread-safe: a single connection guarded by a write lock, WAL enabled for
    file-backed mode, safe to share with the background batch-run thread.

Objects are stored as JSON blobs (`dataclasses.asdict` round-trip), so the
schema never blocks a dataclass field addition.
"""
from __future__ import annotations

import json
import sqlite3
import threading


def open_state_db(path: str | None) -> sqlite3.Connection:
    """Open (or create) the state database. Empty/None path = in-memory."""
    conn = sqlite3.connect(path or ":memory:", check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


class JsonTable:
    """A dict-like key→JSON-document table. Reads deserialize; writes serialize.

    Exposes the small surface the stores need — get/put/all/delete/values plus
    enough dict protocol (__setitem__/get/values) to replace an in-memory dict.
    """

    def __init__(self, conn: sqlite3.Connection, table: str,
                 lock: threading.Lock | None = None):
        self._conn = conn
        self._table = table
        self._lock = lock or threading.Lock()
        with self._lock:
            self._conn.execute(
                f"CREATE TABLE IF NOT EXISTS {table} "
                "(k TEXT PRIMARY KEY, payload TEXT NOT NULL)")
            self._conn.commit()

    # ---------------- write ---------------- #
    def put(self, key: str, payload: dict) -> None:
        blob = json.dumps(payload)
        with self._lock:
            self._conn.execute(
                f"INSERT OR REPLACE INTO {self._table} (k, payload) VALUES (?, ?)",
                (key, blob))
            self._conn.commit()

    def __setitem__(self, key: str, payload: dict) -> None:
        self.put(key, payload)

    def delete(self, key: str) -> bool:
        with self._lock:
            cur = self._conn.execute(
                f"DELETE FROM {self._table} WHERE k = ?", (key,))
            self._conn.commit()
        return cur.rowcount > 0

    def clear(self) -> None:
        with self._lock:
            self._conn.execute(f"DELETE FROM {self._table}")
            self._conn.commit()

    # ---------------- read ---------------- #
    def get(self, key: str, default=None) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                f"SELECT payload FROM {self._table} WHERE k = ?", (key,)
            ).fetchone()
        return json.loads(row[0]) if row else default

    def values(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                f"SELECT payload FROM {self._table}").fetchall()
        return [json.loads(r[0]) for r in rows]

    def keys(self) -> list[str]:
        with self._lock:
            rows = self._conn.execute(
                f"SELECT k FROM {self._table}").fetchall()
        return [r[0] for r in rows]

    def count(self) -> int:
        with self._lock:
            row = self._conn.execute(
                f"SELECT COUNT(*) FROM {self._table}").fetchone()
        return row[0]

    def __getitem__(self, key: str) -> dict:
        payload = self.get(key)
        if payload is None:
            raise KeyError(key)
        return payload

    def __contains__(self, key: str) -> bool:
        return self.get(key) is not None

    def __len__(self) -> int:
        return self.count()
