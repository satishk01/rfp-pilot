"""Tests for the knowledge map: entity index at ingest + provenance lineage."""
import io
import os

from fastapi.testclient import TestClient

os.environ.setdefault("API_KEYS",
                      "admin-a:admin:tenant-a,"
                      "viewer-a:viewer:tenant-a,"
                      "admin-b:admin:tenant-b")
os.environ.setdefault("RATE_LIMIT_RPM", "0")

from discovery.api.app import app  # noqa: E402
from discovery.core.entities import extract_entities  # noqa: E402

client = TestClient(app)
ADMIN = {"X-API-Key": "admin-a"}
OTHER = {"X-API-Key": "admin-b"}


def test_extract_entities_keyphrases():
    ents = extract_entities("SOC 2 Type II certification, GDPR compliance, "
                            "AES-256 encryption at rest")
    low = {e.lower() for e in ents}
    assert "soc 2" in low and "gdpr" in low and "aes-256" in low


def test_extract_entities_empty_and_noise():
    assert extract_entities("") == []
    assert extract_entities("the and of a to in for") == []


def test_extract_entities_caps_phrases():
    ents = extract_entities("We integrate with Salesforce CRM and Microsoft Azure daily.")
    joined = " ".join(ents).lower()
    assert "salesforce" in joined or "azure" in joined


def _upload(body: bytes, name="doc.txt", headers=None):
    return client.post("/documents/upload",
                       files={"file": (name, io.BytesIO(body), "text/plain")},
                       headers=headers or ADMIN)


def _first_question_id(project_id):
    p = client.get(f"/projects/{project_id}", headers=ADMIN).json()
    assert p["questions"], "project has no questions"
    return p["questions"][0]["question_id"]


def test_entities_endpoint_after_upload():
    up = _upload(b"GDPR compliance and AES-256 encryption controls. " * 3)
    assert up.status_code == 201
    r = client.get("/knowledge/entities", headers=ADMIN)
    assert r.status_code == 200
    items = r.json()["items"]
    names = {i["entity"].lower() for i in items}
    assert any("gdpr" in n for n in names)
    gdpr = next(i for i in items if "gdpr" in i["entity"].lower())
    assert len(gdpr["docs"]) >= 1


def test_entities_tenant_isolation():
    _upload(b"GDPR GDPR GDPR GDPR", name="b.txt")
    rb = client.get("/knowledge/entities", headers=OTHER)
    names_b = {i["entity"].lower() for i in rb.json()["items"]}
    assert not any("gdpr" in n for n in names_b)


def test_lineage_for_project_question():
    proj = client.post("/projects", json={"name": "Lineage Test"},
                       headers=ADMIN).json()
    imp = client.post(f"/projects/{proj['project_id']}/import",
                      json={"text": "Q1. Describe your AES-256 key management policy."},
                      headers=ADMIN)
    assert imp.status_code == 200
    qid = _first_question_id(proj["project_id"])
    r = client.get(f"/knowledge/lineage/question/{qid}", headers=ADMIN)
    assert r.status_code == 200
    g = r.json()
    assert g["kind"] == "question"
    node_types = {n["type"] for n in g["nodes"]}
    assert "question" in node_types and "project" in node_types
    assert any(e["rel"] == "has_question" for e in g["edges"])


def test_lineage_import_provenance_links_upload():
    up = _upload(b"1. What is your SLA?\n2. Describe DR.", name="rfp2.txt")
    doc_id = up.json()["upload_id"]
    proj = client.post("/projects", json={"name": "Prov"},
                       headers=ADMIN).json()
    imp = client.post(f"/projects/{proj['project_id']}/import",
                      json={"document_id": doc_id}, headers=ADMIN)
    assert imp.status_code == 200
    qid = _first_question_id(proj["project_id"])
    g = client.get(f"/knowledge/lineage/question/{qid}", headers=ADMIN).json()
    assert any(n["type"] in ("upload", "document") for n in g["nodes"])


def test_lineage_bad_kind_404():
    r = client.get("/knowledge/lineage/bogus/abc", headers=ADMIN)
    assert r.status_code == 404


def test_lineage_missing_object_404():
    r = client.get("/knowledge/lineage/question/nonexistent", headers=ADMIN)
    assert r.status_code == 404
