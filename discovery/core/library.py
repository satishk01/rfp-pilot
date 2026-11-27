"""Answer library — the tenant's living knowledge base of approved responses.

This is the central asset of every commercial RFP platform (skyRFP's "approved
content", Responsive's "content library", SiftHub's "verified knowledge"): a
versioned store of Q&A pairs the AI reuses *verbatim* instead of regenerating,
because approved wording is vetted by legal/InfoSec/product.

Design:
  - Records are versioned; updates bump `version` and keep the embedding fresh.
  - `status` lifecycle: draft -> approved -> (retired). Only `approved` records
    are eligible for auto-fill — drafts are visible but never auto-applied.
  - Matching is semantic: the question is embedded by the platform's active
    embedder and compared by cosine similarity, so a reworded RFP question
    still finds its approved answer.
  - `usage_count` tracks which answers actually win reuse — the "content
    performance" signal commercial tools surface in analytics.

Persistence: records live in a JsonTable (SQLite). `state_path=""` runs the
same code path in-memory for tests/dev; `STATE_PATH` in production makes the
library durable across restarts — the asset outlives the process.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from uuid import uuid4

from discovery.core.persistence import JsonTable, open_state_db
from discovery.providers.base import EmbeddingProvider


@dataclass
class AnswerRecord:
    answer_id: str
    tenant: str
    question: str
    answer: str
    category: str = "general"
    tags: list[str] = field(default_factory=list)
    status: str = "approved"          # draft | approved | retired
    source: str = "manual"            # manual | promoted | imported
    version: int = 1
    usage_count: int = 0
    created_by: str = ""
    created_at: str = ""
    updated_at: str = ""
    embedding: list[float] = field(default_factory=list)


@dataclass
class LibraryMatch:
    record: AnswerRecord
    score: float


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def _to_record(payload: dict) -> AnswerRecord:
    return AnswerRecord(**{k: payload[k] for k in AnswerRecord.__dataclass_fields__})


class AnswerLibrary:
    """Persistent, per-tenant answer library with semantic matching.

    `state_path=None` keeps everything in an in-memory SQLite database (tests,
    offline default). A file path makes the library durable across restarts.
    `db=` allows sharing one connection across stores.
    """

    def __init__(self, state_path: str | None = None,
                 db=None, table: str = "answer_library"):
        self._records = JsonTable(db or open_state_db(state_path), table)

    def save(self, rec: AnswerRecord) -> None:
        """Persist an externally-mutated record (e.g. usage_count bumps)."""
        self._records.put(rec.answer_id, asdict(rec))

    # ---------------- CRUD ---------------- #
    def add(self, *, tenant: str, question: str, answer: str,
            embedder: EmbeddingProvider, category: str = "general",
            tags: list[str] | None = None, status: str = "approved",
            source: str = "manual", actor: str = "") -> AnswerRecord:
        rec = AnswerRecord(
            answer_id=str(uuid4()), tenant=tenant, question=question.strip(),
            answer=answer.strip(), category=category, tags=tags or [],
            status=status, source=source, created_by=actor,
            created_at=_now(), updated_at=_now(),
            embedding=embedder.embed([question])[0],
        )
        self._records.put(rec.answer_id, asdict(rec))
        return rec

    def update(self, answer_id: str, tenant: str, *,
               embedder: EmbeddingProvider, **fields) -> AnswerRecord | None:
        rec = self.get(answer_id, tenant)
        if not rec:
            return None
        question_changed = "question" in fields and fields["question"] != rec.question
        for k in ("question", "answer", "category", "status"):
            if k in fields and fields[k] is not None:
                setattr(rec, k, fields[k])
        if "tags" in fields and fields["tags"] is not None:
            rec.tags = fields["tags"]
        if question_changed:
            rec.embedding = embedder.embed([rec.question])[0]
        rec.version += 1
        rec.updated_at = _now()
        self._records.put(rec.answer_id, asdict(rec))
        return rec

    def delete(self, answer_id: str, tenant: str) -> bool:
        rec = self.get(answer_id, tenant)
        return bool(rec) and self._records.delete(answer_id)

    def get(self, answer_id: str, tenant: str) -> AnswerRecord | None:
        payload = self._records.get(answer_id)
        if not payload:
            return None
        rec = _to_record(payload)
        return rec if rec.tenant == tenant else None

    def list(self, tenant: str, *, category: str | None = None,
             status: str | None = None, tag: str | None = None,
             q: str | None = None) -> list[AnswerRecord]:
        recs = [_to_record(p) for p in self._records.values()]
        recs = [r for r in recs if r.tenant == tenant]
        if category:
            recs = [r for r in recs if r.category == category]
        if status:
            recs = [r for r in recs if r.status == status]
        if tag:
            recs = [r for r in recs if tag in r.tags]
        if q:
            low = q.lower()
            recs = [r for r in recs
                    if low in r.question.lower() or low in r.answer.lower()]
        return sorted(recs, key=lambda r: r.updated_at, reverse=True)

    def count(self, tenant: str) -> int:
        return sum(1 for p in self._records.values()
                   if p.get("tenant") == tenant)

    # ---------------- semantic match ---------------- #
    def match(self, question: str, tenant: str, embedder: EmbeddingProvider,
              *, top_k: int = 3, approved_only: bool = True) -> list[LibraryMatch]:
        """Rank library records against a new question by embedding similarity."""
        vec = embedder.embed([question])[0]
        scored = [
            LibraryMatch(record=r, score=_cosine(vec, r.embedding))
            for r in (
                _to_record(p) for p in self._records.values()
            )
            if r.tenant == tenant and (not approved_only or r.status == "approved")
        ]
        scored.sort(key=lambda m: m.score, reverse=True)
        return scored[:top_k]

    def best(self, question: str, tenant: str, embedder: EmbeddingProvider
             ) -> LibraryMatch | None:
        hits = self.match(question, tenant, embedder, top_k=1)
        return hits[0] if hits else None
