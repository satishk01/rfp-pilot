"""OpenSearch k-NN backend (production). Lazy-imports opensearch-py.

Kept intentionally compact — it implements the same VectorStore Protocol as the
other backends. Index uses a knn_vector field; retrieval is cosine via the knn
query, filtered by tenant. Expand mappings/sharding to your cluster standards.
"""
from __future__ import annotations

from .base import ScoredDoc, StoredDoc, VectorStore


class OpenSearchVectorStore(VectorStore):
    name = "opensearch"

    def __init__(self, hosts: list[str], index: str, dim: int):
        try:
            from opensearchpy import OpenSearch  # noqa: F401
        except ImportError as e:
            raise RuntimeError("opensearch-py not installed (pip install opensearch-py)") from e
        from opensearchpy import OpenSearch
        self._client = OpenSearch(hosts=hosts)
        self._index = index
        self._dim = dim
        if not self._client.indices.exists(index=index):
            self._client.indices.create(index=index, body={
                "settings": {"index": {"knn": True}},
                "mappings": {"properties": {
                    "tenant": {"type": "keyword"},
                    "title": {"type": "text"}, "source_type": {"type": "keyword"},
                    "text": {"type": "text"},
                    "embedding": {"type": "knn_vector", "dimension": dim,
                                  "method": {"name": "hnsw", "space_type": "cosinesimil"}},
                }},
            })

    def upsert(self, doc: StoredDoc) -> None:
        self._client.index(index=self._index, id=doc.doc_id, body={
            "tenant": doc.tenant, "title": doc.title, "source_type": doc.source_type,
            "text": doc.text, "embedding": doc.embedding, "metadata": doc.metadata,
        }, refresh=True)

    def search(self, query_vec: list[float], *, tenant: str = "default",
               top_k: int = 5) -> list[ScoredDoc]:
        body = {"size": top_k, "query": {"bool": {
            "filter": [{"term": {"tenant": tenant}}],
            "must": [{"knn": {"embedding": {"vector": query_vec, "k": top_k}}}],
        }}}
        resp = self._client.search(index=self._index, body=body)
        out: list[ScoredDoc] = []
        for hit in resp["hits"]["hits"]:
            src = hit["_source"]
            out.append(ScoredDoc(
                doc=StoredDoc(doc_id=hit["_id"], tenant=src.get("tenant", "default"),
                              title=src.get("title", ""), source_type=src.get("source_type", ""),
                              text=src.get("text", ""), embedding=[], metadata=src.get("metadata", {})),
                score=float(hit["_score"]),
            ))
        return out

    def count(self, tenant: str | None = None) -> int:
        body = {} if tenant is None else {"query": {"term": {"tenant": tenant}}}
        return self._client.count(index=self._index, body=body)["count"]

    def all(self, tenant: str | None = None) -> list[StoredDoc]:
        body = {"size": 1000, "query": {"match_all": {}} if tenant is None else {"term": {"tenant": tenant}}}
        resp = self._client.search(index=self._index, body=body)
        return [StoredDoc(doc_id=h["_id"], tenant=h["_source"].get("tenant", "default"),
                          title=h["_source"].get("title", ""), source_type=h["_source"].get("source_type", ""),
                          text=h["_source"].get("text", ""), embedding=[],
                          metadata=h["_source"].get("metadata", {})) for h in resp["hits"]["hits"]]

    def delete(self, doc_id: str, tenant: str) -> bool:
        resp = self._client.delete_by_query(index=self._index, refresh=True, body={
            "query": {"bool": {"must": [{"term": {"_id": doc_id}},
                                        {"term": {"tenant": tenant}}]}}})
        return resp.get("deleted", 0) > 0
