"""Grounding pipeline — the trust engine.

Flow for every query:
  1. Embed the query (selected embedding provider).
  2. Retrieve top-k evidence from the selected backend, filtered by tenant.
  3. Enforce the grounding threshold: if the best evidence is too weak, REFUSE
     (no ungrounded generation). This is the no-hallucination guardrail.
  4. Enforce data-boundary policy: a private-only tenant may not use an external
     LLM provider — refuse rather than leak.
  5. Generate strictly from the retrieved evidence, with citations.
  6. Return a PROPOSED artifact (human sign-off happens elsewhere) + eval signals.

The pipeline is provider- and backend-agnostic: everything comes through the
abstractions, so vendor choice never changes the trust guarantees.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from discovery.providers.base import EmbeddingProvider, LLMProvider, ProviderError
from discovery.retrieval.base import ScoredDoc, VectorStore


@dataclass
class Citation:
    doc_id: str
    title: str
    snippet: str
    score: float


@dataclass
class GroundingResult:
    grounded: bool
    message: str
    statement: str | None = None
    citations: list[Citation] = field(default_factory=list)
    grounding_score: float = 0.0
    coverage: float = 0.0
    provider: str | None = None
    model: str | None = None


SYSTEM_PROMPT = (
    "You are a discovery analyst. Answer ONLY using the evidence provided between "
    "<evidence> tags. If the evidence does not support an answer, say so. Never "
    "introduce facts not present in the evidence. Every answer is a PROPOSAL for "
    "human review."
)


def _snippet(text: str, width: int = 200) -> str:
    return text[:width].strip()


def run_grounded_query(
    query: str,
    *,
    tenant: str,
    embedder: EmbeddingProvider,
    store: VectorStore,
    llm: LLMProvider,
    threshold: float,
    top_k: int,
    private_only: bool,
) -> GroundingResult:
    # 4 (pre-check). Boundary policy: refuse external providers for private tenants.
    if private_only and llm.data_boundary != "private":
        return GroundingResult(
            grounded=False,
            message=(f"Tenant '{tenant}' requires a private data boundary; configured LLM "
                     f"provider '{llm.name}' is external. Refusing to send evidence off-boundary."),
        )

    # 1-2. Embed + retrieve.
    query_vec = embedder.embed([query])[0]
    hits: list[ScoredDoc] = store.search(query_vec, tenant=tenant, top_k=top_k)

    # 3. Grounding guardrail.
    best = hits[0].score if hits else 0.0
    if not hits or best < threshold:
        return GroundingResult(
            grounded=False,
            message=("No sufficiently relevant evidence in the corpus "
                     f"(best score {best:.3f} < threshold {threshold:.3f}). "
                     "The platform will not generate an ungrounded answer."),
            grounding_score=round(best, 3),
        )

    citations = [
        Citation(doc_id=h.doc.doc_id, title=h.doc.title,
                 snippet=_snippet(h.doc.text), score=round(h.score, 3))
        for h in hits
    ]

    # 5. Generate strictly from evidence.
    evidence_block = "\n".join(f"<evidence>{h.doc.text}</evidence>" for h in hits)
    prompt = f"Question: {query}\n\nEvidence:\n{evidence_block}\n\nAnswer (proposal):"
    try:
        completion = llm.generate(SYSTEM_PROMPT, prompt)
    except ProviderError as e:
        return GroundingResult(grounded=False, message=f"Generation failed: {e}")

    total = store.count(tenant=tenant)
    coverage = round(len(hits) / total, 3) if total else 0.0

    return GroundingResult(
        grounded=True,
        message="Proposed artifact created.",
        statement=completion.text,
        citations=citations,
        grounding_score=round(best, 3),
        coverage=coverage,
        provider=completion.provider,
        model=completion.model,
    )
