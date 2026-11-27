"""End-to-end RFP/RFI workflow tests: ingestion, shredding, library, projects,
batch auto-answer, review, promotion, matrix, export, search, rate limiting."""
import io
import os
import sys
import zipfile

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

# Mirror test_discovery.py's env (superset) — must be set before app import.
os.environ["API_KEYS"] = (
    "admin-a:admin:tenant-a,"
    "viewer-a:viewer:tenant-a,"
    "admin-b:admin:tenant-b,"
    "admin-p:admin:tenant-private"
)
os.environ["PRIVATE_ONLY_TENANTS"] = "tenant-private"
os.environ["GROUNDING_THRESHOLD"] = "0.15"
os.environ.setdefault("RATE_LIMIT_RPM", "0")  # disabled for functional tests

from discovery.api import app as appmod  # noqa: E402
from discovery.api.app import app  # noqa: E402
from discovery.core.documents import chunk_text, extract_text, render_docx  # noqa: E402
from discovery.core.extraction import categorize, extract_requirements  # noqa: E402
from discovery.core.ratelimit import RateLimitMiddleware  # noqa: E402

client = TestClient(app)
H = {"admin-a": {"X-API-Key": "admin-a"},
     "viewer-a": {"X-API-Key": "viewer-a"},
     "admin-b": {"X-API-Key": "admin-b"},
     "admin-p": {"X-API-Key": "admin-p"}}


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _upload(key, filename, content: bytes, source_type="rfp_doc"):
    return client.post("/documents/upload",
                       files={"file": (filename, io.BytesIO(content))},
                       params={"source_type": source_type},
                       headers=H[key])


def _mk_xlsx() -> bytes:
    """Minimal xlsx: one row 'Security question | answer' via raw OOXML."""
    shared = """<?xml version="1.0"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><si><t>What encryption standards does the platform support?</t></si><si><t>AES-256 at rest</t></si><si><t>Describe your incident response process.</t></si></sst>"""
    sheet = """<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>
<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>
<row r="2"><c r="A2" t="s"><v>2</v></c></row>
</sheetData></worksheet>"""
    ct = """<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/></Types>"""
    rels = """<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="r2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/></Relationships>"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("xl/_rels/workbook.xml.rels", rels)
        z.writestr("xl/worksheets/sheet1.xml", sheet)
        z.writestr("xl/sharedStrings.xml", shared)
    return buf.getvalue()


def _mk_docx_with_table() -> bytes:
    """Minimal docx containing a table row: 'question | answer'."""
    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    doc = f"""<?xml version="1.0"?><w:document xmlns:w="{W}"><w:body>
<w:p><w:r><w:t>Vendor Security Questionnaire</w:t></w:r></w:p>
<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Does the solution support SSO?</w:t></w:r></w:p></w:tc>
<w:tc><w:p><w:r><w:t>SAML and OIDC</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
<w:p><w:r><w:t>End of document.</w:t></w:r></w:p>
</w:body></w:document>"""
    ct = """<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>"""
    rels = """<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", doc)
    return buf.getvalue()


SAMPLE_RFP = """\
SECTION 1: COMPANY OVERVIEW
1.1 Describe your company's experience delivering automotive platforms.
1.2 How many production deployments have you completed?

SECTION 2: SECURITY AND COMPLIANCE
2.1 The vendor shall maintain SOC 2 Type II certification throughout the engagement.
2.2 What encryption standards are used for data at rest and in transit?
2.3 Describe your incident response and breach notification process.

SECTION 3: COMMERCIAL
3.1 The vendor must provide a firm fixed-price quotation.
3.2 Optional: describe volume discount structures.

Response due: December 15, 2025
"""


# --------------------------------------------------------------------------- #
# unit-level: parsing / chunking / shredding
# --------------------------------------------------------------------------- #
def test_chunk_text_splits_long_docs():
    text = "\n\n".join(f"Paragraph {i} with enough words to matter." for i in range(60))
    chunks = chunk_text(text, max_chars=300, overlap=40)
    assert len(chunks) > 1
    assert all(len(c) <= 400 for c in chunks)


def test_extract_txt_and_csv():
    assert "hello" in extract_text("a.txt", b"hello world").text
    assert "a,b" in extract_text("d.csv", b"a,b\n1,2").text


def test_extract_docx_roundtrip_and_tables():
    docx = render_docx([{"title": "T", "blocks": [{"paragraphs": ["Body line here."]}]}])
    parsed = extract_text("t.docx", docx)
    assert "Body line here" in parsed.text
    tbl = extract_text("q.docx", _mk_docx_with_table())
    assert "Does the solution support SSO? | SAML and OIDC" in tbl.text


def test_extract_xlsx_matrix_rows():
    parsed = extract_text("q.xlsx", _mk_xlsx())
    assert "What encryption standards does the platform support? | AES-256 at rest" in parsed.text
    assert "Describe your incident response process." in parsed.text


def test_extract_bad_file_rejected():
    with pytest.raises(Exception):
        extract_text("evil.docx", b"not a zip")


def test_shredder_extracts_questions_requirements_meta():
    res = extract_requirements(SAMPLE_RFP)
    texts = [r.text for r in res.requirements]
    assert any("experience delivering automotive platforms" in t for t in texts)
    assert any("SOC 2 Type II" in t for t in texts)
    soc2 = next(r for r in res.requirements if "SOC 2" in r.text)
    assert soc2.mandatory and soc2.kind == "requirement"
    optional = next(r for r in res.requirements if "volume discount" in r.text)
    assert not optional.mandatory
    assert res.stats["mandatory"] >= 2
    assert "December 15, 2025" in res.deadlines
    assert len(res.sections) >= 3


def test_categorize():
    assert categorize("What encryption does the platform support?") == "security"
    assert categorize("Provide your pricing and license fees") == "pricing"
    assert categorize("unrelated words") == "general"


# --------------------------------------------------------------------------- #
# API: document upload + lifecycle
# --------------------------------------------------------------------------- #
def test_document_upload_txt_chunked_and_listed():
    r = _upload("admin-a", "policy.txt",
                b"Data retention policy: we retain customer data for 30 days. " * 40)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["content_type"] == "text"
    assert body["chunks"] >= 1
    listing = client.get("/documents", headers=H["admin-a"]).json()
    assert listing["count"] >= 1
    doc_id = body["doc_ids"][0]
    got = client.get(f"/documents/{doc_id}", headers=H["admin-a"])
    assert got.status_code == 200 and "Data retention policy" in got.json()["text"]


def test_document_upload_docx_and_xlsx():
    assert _upload("admin-a", "kb.docx", _mk_docx_with_table()).status_code == 201
    r = _upload("admin-a", "q.xlsx", _mk_xlsx())
    assert r.status_code == 201
    assert r.json()["extraction_preview"]["total"] >= 1


def test_document_upload_garbage_422():
    r = _upload("admin-a", "bad.docx", b"\x00\x01garbage")
    assert r.status_code == 422


def test_document_delete_and_tenant_guard():
    doc_id = _upload("admin-a", "del.txt", b"deletable content").json()["doc_ids"][0]
    # tenant-b cannot delete tenant-a's doc
    assert client.delete(f"/documents/{doc_id}", headers=H["admin-b"]).status_code == 404
    assert client.delete(f"/documents/{doc_id}", headers=H["admin-a"]).status_code == 200
    assert client.get(f"/documents/{doc_id}", headers=H["admin-a"]).status_code == 404


def test_extract_endpoint_text_and_document():
    r = client.post("/extract", json={"text": SAMPLE_RFP}, headers=H["admin-a"])
    assert r.status_code == 200
    assert r.json()["stats"]["total"] >= 5
    up = _upload("admin-a", "rfp.txt", SAMPLE_RFP.encode()).json()
    r2 = client.post("/extract", json={"document_id": up["upload_id"]},
                     headers=H["admin-a"])
    assert r2.status_code == 200 and r2.json()["stats"]["total"] >= 5


# --------------------------------------------------------------------------- #
# API: answer library
# --------------------------------------------------------------------------- #
def test_library_crud_match_versioning():
    r = client.post("/library", json={
        "question": "What is your standard data retention period?",
        "answer": "Customer data is retained for 30 days then permanently deleted.",
        "tags": ["data"]}, headers=H["admin-a"])
    assert r.status_code == 201, r.text
    rec = r.json()
    assert rec["category"] == "privacy"  # auto-categorized
    aid = rec["answer_id"]

    m = client.post("/library/match", json={
        "question": "What is your data retention period for customer data?"}, headers=H["admin-a"]).json()
    assert m["matches"][0]["answer_id"] == aid
    assert m["matches"][0]["score"] > 0.3

    u = client.patch(f"/library/{aid}", json={
        "answer": "Customer data is retained for 90 days."}, headers=H["admin-a"])
    assert u.json()["version"] == 2

    # tenant-b cannot see it
    assert client.get(f"/library/{aid}", headers=H["admin-b"]).status_code == 404
    assert client.delete(f"/library/{aid}", headers=H["admin-b"]).status_code == 404
    assert client.delete(f"/library/{aid}", headers=H["admin-a"]).status_code == 200


def test_library_viewer_cannot_write():
    r = client.post("/library", json={"question": "q?", "answer": "a"},
                    headers=H["viewer-a"])
    assert r.status_code == 403


# --------------------------------------------------------------------------- #
# API: projects — full workflow
# --------------------------------------------------------------------------- #
def test_project_full_workflow():
    # Corpus doc for generated answers.
    client.post("/ingest", json={
        "title": "Incident Response Plan", "source_type": "policy",
        "text": ("Our incident response process includes 24x7 triage, one-hour "
                 "escalation to the security team, customer notification within "
                 "24 hours of confirmed breach, and post-incident review.")},
        headers=H["admin-a"])
    # Approved library answer that should auto-fill.
    client.post("/library", json={
        "question": "Describe your company's experience delivering automotive platforms.",
        "answer": "We have delivered automotive platforms for 12 OEMs across 40 deployments."},
        headers=H["admin-a"])

    # Create + import via shredding.
    p = client.post("/projects", json={
        "name": "Acme OEM Sourcing RFP", "kind": "rfp",
        "due_date": "2099-12-31T00:00:00Z"}, headers=H["admin-a"]).json()
    pid = p["project_id"]

    imp = client.post(f"/projects/{pid}/import", json={"text": SAMPLE_RFP},
                      headers=H["admin-a"])
    assert imp.status_code == 200 and imp.json()["questions_added"] >= 5

    # Go/no-go pre-run.
    an = client.get(f"/projects/{pid}/analyze", headers=H["admin-a"]).json()
    assert 0 <= an["fit_score"] <= 100
    assert an["recommendation"] in {"bid", "review", "likely_no_bid"}

    # Batch run.
    run = client.post(f"/projects/{pid}/run", json={}, headers=H["admin-a"])
    assert run.status_code == 200, run.text
    s = run.json()["summary"]
    assert s["answered_library"] >= 1       # near-identical library question reused
    assert s["answered_generated"] >= 1     # incident response found in corpus

    proj = client.get(f"/projects/{pid}", headers=H["admin-a"]).json()
    lib_q = next(q for q in proj["questions"] if q["answer_source"] == "library")
    assert lib_q["status"] == "drafted"
    assert "40 deployments" in lib_q["answer"]

    # Assign + manual answer + review.
    qid = lib_q["question_id"]
    assert client.post(f"/projects/{pid}/questions/{qid}/assign",
                       json={"assignee": "sme@acme"}, headers=H["admin-a"]
                       ).json()["assignee"] == "sme@acme"
    rv = client.post(f"/projects/{pid}/questions/{qid}/review",
                     json={"decision": "approved"}, headers=H["admin-a"])
    assert rv.json()["status"] == "approved"

    # Viewer lacks review privilege.
    assert client.post(f"/projects/{pid}/questions/{qid}/review",
                       json={"decision": "rejected"}, headers=H["viewer-a"]
                       ).status_code == 403

    # Promote approved answer into the library (feedback loop).
    pm = client.post(f"/projects/{pid}/questions/{qid}/promote",
                     headers=H["admin-a"])
    assert pm.status_code == 201 and pm.json()["library"]["source"] == "promoted"

    # Compliance matrix.
    mx = client.get(f"/projects/{pid}/matrix", headers=H["admin-a"]).json()
    assert mx["progress"]["total_questions"] >= 5
    assert any(sec for sec in mx["sections"])

    # Exports.
    csv_r = client.get(f"/projects/{pid}/export?format=csv", headers=H["admin-a"])
    assert "Seq,Section" in csv_r.text and "automotive" in csv_r.text
    md = client.get(f"/projects/{pid}/export?format=markdown", headers=H["admin-a"])
    assert "# Acme OEM Sourcing RFP" in md.text
    dx = client.get(f"/projects/{pid}/export?format=docx", headers=H["admin-a"])
    assert dx.status_code == 200 and dx.content[:2] == b"PK"  # valid zip/docx
    # exported docx parses back through our own reader
    assert "automotive" in extract_text("export.docx", dx.content).text


def test_project_import_explicit_and_isolation():
    p = client.post("/projects", json={"name": "Quick DDQ", "kind": "ddq"},
                    headers=H["admin-b"]).json()
    pid = p["project_id"]
    imp = client.post(f"/projects/{pid}/import",
                      json={"questions": ["What is your uptime SLA?",
                                          "Describe your backup strategy."]},
                      headers=H["admin-b"])
    assert imp.json()["questions_added"] == 2
    # tenant-a cannot see tenant-b's project
    assert client.get(f"/projects/{pid}", headers=H["admin-a"]).status_code == 404
    assert client.get("/projects", headers=H["admin-a"]).json()["count"] >= 1
    assert all(pp["tenant"] == "tenant-b"
               for pp in client.get("/projects", headers=H["admin-b"]).json()["items"])
    # admin delete works, viewer blocked
    assert client.delete(f"/projects/{pid}", headers=H["viewer-a"]).status_code == 403


def test_project_unanswered_flagged():
    p = client.post("/projects", json={"name": "Sparse RFP"}, headers=H["admin-b"]).json()
    pid = p["project_id"]
    client.post(f"/projects/{pid}/import",
                json={"questions": ["zzz qxjk vorpal snib lunarfizzle?"]},
                headers=H["admin-b"])
    run = client.post(f"/projects/{pid}/run", json={}, headers=H["admin-b"])
    assert run.json()["summary"]["unanswered"] == 1


# --------------------------------------------------------------------------- #
# API: search + pagination + rate limiting
# --------------------------------------------------------------------------- #
def test_search_endpoint():
    client.post("/ingest", json={
        "title": "Failover Design", "source_type": "arch",
        "text": "Active-active failover across two regions with automated DNS cutover."},
        headers=H["admin-a"])
    r = client.get("/search", params={"q": "failover regions dns cutover"},
                   headers=H["admin-a"])
    assert r.status_code == 200
    assert r.json()["hits"][0]["title"] == "Failover Design"


def test_pagination_on_lists():
    r = client.get("/artifacts", params={"limit": 1, "offset": 0}, headers=H["admin-a"])
    body = r.json()
    assert body["limit"] == 1 and len(body["items"]) <= 1


def test_rate_limit_middleware():
    limited = FastAPI()

    @limited.get("/ping")
    def ping():
        return {"ok": True}

    limited.add_middleware(RateLimitMiddleware, requests_per_minute=3)
    c = TestClient(limited)
    assert [c.get("/ping").status_code for _ in range(3)] == [200, 200, 200]
    r = c.get("/ping")
    assert r.status_code == 429 and "Retry-After" in r.headers


# --------------------------------------------------------------------------- #
# health reflects v2
# --------------------------------------------------------------------------- #
def test_health_v2():
    assert client.get("/health").json()["version"] == "2.0.0"


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))


# --------------------------------------------------------------------------- #
# sqlite backend — persistent local vector store (no Postgres needed)
# --------------------------------------------------------------------------- #
def test_sqlite_store_persistence_isolation_delete(tmp_path):
    from discovery.providers.local import HashingEmbeddingProvider
    from discovery.retrieval.base import StoredDoc
    from discovery.retrieval.sqlite_store import SQLiteVectorStore

    emb = HashingEmbeddingProvider()
    db = str(tmp_path / "v.db")
    store = SQLiteVectorStore(path=db)
    doc = StoredDoc(doc_id="d1", title="Retention", source_type="policy",
                    text="customer data is retained for 30 days then deleted",
                    embedding=emb.embed(["customer data is retained for 30 days then deleted"])[0],
                    tenant="t1")
    store.upsert(doc)
    store.upsert(StoredDoc(doc_id="d2", title="Other tenant", source_type="policy",
                           text="customer data is retained for 30 days then deleted",
                           embedding=emb.embed(["customer data is retained for 30 days then deleted"])[0],
                           tenant="t2"))

    hits = store.search(emb.embed(["customer data retained deleted"])[0], tenant="t1")
    assert hits[0].doc.doc_id == "d1" and hits[0].score > 0.5
    assert all(h.doc.tenant == "t1" for h in hits)          # isolation
    assert store.count("t1") == 1 and store.count() == 2

    store2 = SQLiteVectorStore(path=db)                     # persistence across instances
    assert store2.count() == 2
    assert store2.search(emb.embed(["data retention"])[0], tenant="t2")[0].doc.doc_id == "d2"

    assert not store2.delete("d1", "t2")                    # cross-tenant delete refused
    assert store2.delete("d1", "t1") and store2.count("t1") == 0


def test_sqlite_matches_memory_scores(tmp_path):
    from discovery.providers.local import HashingEmbeddingProvider
    from discovery.retrieval.base import StoredDoc
    from discovery.retrieval.memory import InMemoryVectorStore
    from discovery.retrieval.sqlite_store import SQLiteVectorStore

    emb = HashingEmbeddingProvider()
    text = "edi vda edifact supplier call-off cumulative management"
    vec = emb.embed([text])[0]
    mem, sq = InMemoryVectorStore(), SQLiteVectorStore(path=str(tmp_path / "v.db"))
    for s in (mem, sq):
        s.upsert(StoredDoc(doc_id="x", title="EDI", source_type="spec",
                           text=text, embedding=vec, tenant="t"))
    q = emb.embed(["edi call-off cumulative"])[0]
    assert mem.search(q, tenant="t")[0].score == pytest.approx(
        sq.search(q, tenant="t")[0].score, abs=1e-6)        # identical scoring


def test_sqlite_registered_backend():
    assert "sqlite" in client.get("/providers").json()["retrieval_backends"]


def test_import_empty_question_list_422():
    """Importing a blank/empty question list must fail clearly, not silently 200."""
    p = client.post("/projects", json={"name": "EmptyImport"}, headers=H["admin-b"]).json()
    r = client.post(f"/projects/{p['project_id']}/import",
                    json={"questions": ["", "  ", "\n"]}, headers=H["admin-b"])
    assert r.status_code == 422
