"""Production-quality test suite: providers, retrieval, grounding, RBAC, tenancy."""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pytest
from fastapi.testclient import TestClient

# Configure multi-tenant + a private-only tenant BEFORE importing the app.
os.environ["API_KEYS"] = (
    "admin-a:admin:tenant-a,"
    "viewer-a:viewer:tenant-a,"
    "admin-b:admin:tenant-b,"
    "admin-p:admin:tenant-private"
)
os.environ["PRIVATE_ONLY_TENANTS"] = "tenant-private"
os.environ["GROUNDING_THRESHOLD"] = "0.15"

from discovery.api.app import app  # noqa: E402

client = TestClient(app)
H = {"admin-a": {"X-API-Key": "admin-a"},
     "viewer-a": {"X-API-Key": "viewer-a"},
     "admin-b": {"X-API-Key": "admin-b"},
     "admin-p": {"X-API-Key": "admin-p"}}


def _ingest(key, title, text, stype="process_doc"):
    return client.post("/ingest", json={"title": title, "source_type": stype, "text": text}, headers=H[key])


# ---- providers / health ----
def test_health_and_providers():
    assert client.get("/health").json()["llm_provider"] == "local-extractive"
    p = client.get("/providers").json()
    assert "bedrock" in p["llms"] and "self-hosted" in p["llms"]
    assert "pgvector" in p["retrieval_backends"] and "opensearch" in p["retrieval_backends"]


# ---- auth ----
def test_missing_key_rejected():
    assert client.post("/query", json={"query": "x"}).status_code == 401


def test_rbac_viewer_cannot_ingest():
    r = _ingest("viewer-a", "T", "some text")
    assert r.status_code == 403


# ---- grounding ----
def test_grounded_query_returns_proposed_with_citations():
    _ingest("admin-a", "Order Release",
            "Large dealer orders that fail automatic release are routed to an analyst for manual review.")
    r = client.post("/query", json={"query": "large dealer orders failing automatic release analyst review"},
                    headers=H["admin-a"]).json()
    assert r["grounded"] is True
    assert r["artifact"]["status"] == "proposed"
    assert len(r["artifact"]["citations"]) >= 1
    assert r["artifact"]["provider"] == "local-extractive"


def test_guardrail_refuses_without_evidence():
    r = client.post("/query", json={"query": "zzz quantum lunar oxygen recycling schematics xyzzy"},
                    headers=H["admin-b"]).json()  # tenant-b has no docs
    assert r["grounded"] is False
    assert r["artifact"] is None


# ---- tenant isolation ----
def test_tenant_isolation():
    _ingest("admin-a", "A-only", "tenant a confidential allocation rules for toledo plant")
    # tenant-b queries the SAME terms but must not see tenant-a's doc
    r = client.post("/query", json={"query": "tenant a confidential allocation rules toledo plant"},
                    headers=H["admin-b"]).json()
    assert r["grounded"] is False


def test_review_requires_same_tenant():
    _ingest("admin-a", "Doc", "edi vda edifact call-off cumulative management supplier")
    q = client.post("/query", json={"query": "edi vda edifact call-off cumulative management"},
                    headers=H["admin-a"]).json()
    aid = q["artifact"]["artifact_id"]
    # tenant-b cannot review tenant-a's artifact
    r = client.post(f"/artifacts/{aid}/review", json={"decision": "approved"}, headers=H["admin-b"])
    assert r.status_code == 404
    # tenant-a can
    ok = client.post(f"/artifacts/{aid}/review", json={"decision": "approved"}, headers=H["admin-a"])
    assert ok.json()["status"] == "approved"


# ---- data-boundary policy ----
def test_private_only_tenant_refuses_external_provider():
    # Active LLM is local-extractive (private), so a normal grounded query works
    # even for a private-only tenant. Now simulate an EXTERNAL provider.
    from discovery.api import app as appmod

    class FakeExternalLLM:
        name = "openai"
        data_boundary = "external"
        model = "gpt-x"
        def generate(self, system, prompt, *, temperature=0.0, max_tokens=512):
            raise AssertionError("must not be called for a private-only tenant")

    original = appmod._llm
    appmod._llm = FakeExternalLLM()
    try:
        _ingest("admin-p", "P", "private tenant discovery content about scheduling sequencing")
        r = client.post("/query", json={"query": "private tenant scheduling sequencing content"},
                        headers=H["admin-p"]).json()
        assert r["grounded"] is False
        assert "private data boundary" in r["message"]
    finally:
        appmod._llm = original


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
