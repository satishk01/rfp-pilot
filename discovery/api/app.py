"""Production FastAPI app — RFPilot, the AI RFP/RFI response platform.

Composition root: builds providers + retrieval backend from config at startup,
then exposes the full commercial workflow:

  /documents/*        multi-format ingestion (pdf/docx/xlsx/csv/txt) + chunking
  /extract            RFP "shredding" — questions, requirements, sections, deadlines
  /library/*          versioned approved-answer knowledge base + semantic match
  /projects/*         RFP workspace: import → batch auto-answer → SME review → export
  /query, /artifacts  governed grounded Q&A with human-in-the-loop sign-off
  /search             semantic corpus search
  /metrics, /audit    evaluation + auditability
  auth, tenant isolation, data-boundary policy, rate limiting throughout
"""
from __future__ import annotations

import logging
import os
import threading
from enum import Enum
from uuid import uuid4

from fastapi import Depends, FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from discovery.core import audit
from discovery.core.auth import Principal, authenticate, require
from discovery.core.documents import (DocumentParseError, chunk_text, csv_rows,
                                      extract_text, render_docx)
from discovery.core.entities import extract_entities
from discovery.core.extraction import categorize, extract_requirements
from discovery.core.grounding import run_grounded_query
from discovery.core.lineage import build_lineage
from discovery.core.library import AnswerLibrary
from discovery.core.persistence import JsonTable, open_state_db
from discovery.core.projects import (ProjectStore, ProjectQuestion, analyze_fit,
                                     answer_project, compliance_matrix, export_csv,
                                     export_docx_pages, export_json, export_markdown)
from discovery.core.projects import _now
from discovery.core.ratelimit import RateLimitMiddleware
from discovery.core.settings import get_settings
from discovery.providers.registry import (available_embeddings, available_llms,
                                          build_embedding, build_llm)
from discovery.retrieval.base import StoredDoc
from discovery.retrieval.registry import available_backends, build_store

logging.basicConfig(level=logging.INFO, format="%(message)s")

app = FastAPI(title="RFPilot — AI RFP/RFI Response Platform (multi-vendor, production)",
              version="2.0.0")

# ----- composition root (built once at startup) -----
_settings = get_settings()
_embedder = build_embedding(_settings.embedding_provider)
_store = build_store(_settings.retrieval_backend, dim=getattr(_embedder, "dim", _settings.embedding_dim),
                     settings=_settings.retrieval_settings())
_llm = build_llm(_settings.llm_provider)

# Long-lived platform state — one SQLite file (STATE_PATH) holds the answer
# library, projects, artifacts and jobs. Empty path = in-memory (dev/tests).
_state_db = open_state_db(_settings.state_path or None)
_library = AnswerLibrary(db=_state_db)
_projects = ProjectStore(db=_state_db)

app.add_middleware(RateLimitMiddleware, requests_per_minute=_settings.rate_limit_rpm)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_settings.cors(),
    allow_methods=["*"],
    allow_headers=["*"],
)

# Review artifacts + batch-run jobs — persisted in the same state DB.
ARTIFACTS = JsonTable(_state_db, "artifacts")
JOBS = JsonTable(_state_db, "jobs")

# A restart can only leave a job in "running" — mark those interrupted so the
# UI surfaces a truthful state instead of a spinner that never finishes.
for _j in JOBS.values():
    if _j.get("status") == "running":
        _j["status"] = "interrupted"
        JOBS.put(_j["job_id"], _j)


class ArtifactStatus(str, Enum):
    PROPOSED = "proposed"
    APPROVED = "approved"
    REJECTED = "rejected"


# ---------------- schemas ----------------
class IngestRequest(BaseModel):
    title: str
    source_type: str
    text: str


class QueryRequest(BaseModel):
    query: str
    kind: str = "answer"


class ReviewRequest(BaseModel):
    decision: ArtifactStatus


class ExtractRequest(BaseModel):
    text: str | None = None
    document_id: str | None = None   # stored doc id OR an upload's parent id


class LibraryCreateRequest(BaseModel):
    question: str
    answer: str
    category: str | None = None          # None = auto-categorize
    tags: list[str] = Field(default_factory=list)
    status: str = "approved"


class LibraryUpdateRequest(BaseModel):
    question: str | None = None
    answer: str | None = None
    category: str | None = None
    tags: list[str] | None = None
    status: str | None = None


class LibraryMatchRequest(BaseModel):
    question: str
    top_k: int = 3


class ProjectCreateRequest(BaseModel):
    name: str
    kind: str = "rfp"
    due_date: str | None = None      # ISO-8601


class ImportRequest(BaseModel):
    text: str | None = None          # raw RFP text to shred
    document_id: str | None = None   # stored doc / upload parent id to shred
    questions: list[str] | None = None  # explicit question list (skip shredding)


class RunRequest(BaseModel):
    only_pending: bool = True        # False = re-answer everything
    wait: bool = True                # False = run as a background job, poll /jobs/{id}


class ManualAnswerRequest(BaseModel):
    answer: str


class AssignRequest(BaseModel):
    assignee: str


class QuestionReviewRequest(BaseModel):
    decision: str                    # approved | rejected
    comment: str | None = None


# ---------------- helpers ----------------
def _private_only(principal: Principal) -> bool:
    return principal.tenant in _settings.private_only()


def _paginate(items: list, limit: int, offset: int) -> dict:
    return {"count": len(items), "limit": limit, "offset": offset,
            "items": items[offset:offset + limit]}


def _doc_dict(d: StoredDoc) -> dict:
    return {"doc_id": d.doc_id, "title": d.title, "source_type": d.source_type,
            "tenant": d.tenant, "metadata": d.metadata,
            "text_preview": d.text[:300]}


def _find_doc_text(tenant: str, doc_or_parent_id: str) -> str | None:
    """Resolve a doc id OR an upload parent id into concatenated text."""
    docs = _store.all(tenant=tenant)
    direct = [d for d in docs if d.doc_id == doc_or_parent_id]
    if direct:
        return "\n".join(d.text for d in direct)
    chunks = [d for d in docs if d.metadata.get("parent") == doc_or_parent_id]
    if chunks:
        chunks.sort(key=lambda d: d.metadata.get("chunk", 0))
        return "\n".join(d.text for d in chunks)
    return None


def _get_project_or_404(project_id: str, principal: Principal):
    p = _projects.get(project_id, principal.tenant)
    if not p:
        raise HTTPException(404, "Project not found")
    return p


def _get_question_or_404(project, question_id: str) -> ProjectQuestion:
    for q in project.questions:
        if q.question_id == question_id:
            return q
    raise HTTPException(404, "Question not found")


# ---------------- platform ----------------
@app.get("/health")
def health():
    return {
        "status": "ok",
        "version": "2.0.0",
        "llm_provider": _llm.name,
        "llm_data_boundary": _llm.data_boundary,
        "embedding_provider": _embedder.name,
        "retrieval_backend": _store.name,
        "rate_limit_rpm": _settings.rate_limit_rpm,
    }


@app.get("/providers")
def providers():
    """Discoverability: what vendors/backends this deployment can select."""
    return {
        "llms": available_llms(),
        "embeddings": available_embeddings(),
        "retrieval_backends": available_backends(),
        "active": {"llm": _llm.name, "embedding": _embedder.name, "retrieval": _store.name},
    }


# ---------------- ingestion ----------------
@app.post("/ingest", status_code=201)
def ingest(req: IngestRequest, principal: Principal = Depends(authenticate)):
    """Raw-text ingest (kept for programmatic use; files go to /documents/upload)."""
    require(principal, "ingest")
    doc_id = str(uuid4())
    vec = _embedder.embed([req.text])[0]
    _store.upsert(StoredDoc(doc_id=doc_id, title=req.title, source_type=req.source_type,
                            text=req.text, embedding=vec, tenant=principal.tenant,
                            metadata={"entities": extract_entities(req.text)}))
    audit.record("ingest", actor=principal.api_key, tenant=principal.tenant,
                 doc_id=doc_id, source_type=req.source_type)
    return {"doc_id": doc_id, "tenant": principal.tenant}


@app.post("/documents/upload", status_code=201)
async def upload_document(file: UploadFile = File(...),
                          source_type: str = "rfp_doc",
                          auto_chunk: bool = True,
                          principal: Principal = Depends(authenticate)):
    """Multi-format ingestion: pdf/docx/xlsx/csv/txt → parse → chunk → embed.

    Returns an upload_id that references the whole document (all chunks share
    metadata.parent), plus a requirement-extraction preview so callers can
    immediately see what the shredder found.
    """
    require(principal, "ingest")
    data = await file.read()
    try:
        parsed = extract_text(file.filename or "upload", data)
    except DocumentParseError as e:
        raise HTTPException(422, str(e)) from e
    if not parsed.text.strip():
        raise HTTPException(422, "No extractable text found in file.")

    chunks = (chunk_text(parsed.text, max_chars=_settings.chunk_chars,
                         overlap=_settings.chunk_overlap)
              if auto_chunk else [parsed.text])
    upload_id = str(uuid4())
    doc_ids = []
    for i, chunk in enumerate(chunks):
        doc_id = str(uuid4())
        vec = _embedder.embed([chunk])[0]
        _store.upsert(StoredDoc(
            doc_id=doc_id, title=parsed.filename, source_type=source_type,
            text=chunk, embedding=vec, tenant=principal.tenant,
            metadata={"parent": upload_id, "filename": parsed.filename,
                      "content_type": parsed.content_type,
                      "chunk": i, "total_chunks": len(chunks),
                      "entities": extract_entities(chunk)}))
        doc_ids.append(doc_id)

    preview = extract_requirements(parsed.text)
    audit.record("document_upload", actor=principal.api_key, tenant=principal.tenant,
                 upload_id=upload_id, filename=parsed.filename,
                 content_type=parsed.content_type, chunks=len(chunks),
                 requirements_found=preview.stats["total"])
    return {
        "upload_id": upload_id,
        "filename": parsed.filename,
        "content_type": parsed.content_type,
        "pages": parsed.pages,
        "chunks": len(chunks),
        "doc_ids": doc_ids,
        "extraction_preview": preview.stats,
        "deadlines_found": preview.deadlines,
    }


@app.get("/documents")
def list_documents(limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0),
                   principal: Principal = Depends(authenticate)):
    require(principal, "read")
    docs = [_doc_dict(d) for d in _store.all(tenant=principal.tenant)]
    return _paginate(docs, limit, offset)


@app.get("/documents/{doc_id}")
def get_document(doc_id: str, principal: Principal = Depends(authenticate)):
    require(principal, "read")
    for d in _store.all(tenant=principal.tenant):
        if d.doc_id == doc_id:
            out = _doc_dict(d)
            out["text"] = d.text
            return out
    raise HTTPException(404, "Document not found")


@app.delete("/documents/{doc_id}")
def delete_document(doc_id: str, principal: Principal = Depends(authenticate)):
    require(principal, "ingest")
    if not _store.delete(doc_id, principal.tenant):
        raise HTTPException(404, "Document not found")
    audit.record("document_delete", actor=principal.api_key,
                 tenant=principal.tenant, doc_id=doc_id)
    return {"deleted": doc_id}


# ---------------- extraction (RFP shredding) ----------------
@app.post("/extract")
def extract(req: ExtractRequest, principal: Principal = Depends(authenticate)):
    """Shred RFP/RFI text (or a stored document) into structured requirements."""
    require(principal, "read")
    if req.text:
        text = req.text
    elif req.document_id:
        text = _find_doc_text(principal.tenant, req.document_id)
        if text is None:
            raise HTTPException(404, "Document not found")
    else:
        raise HTTPException(400, "Provide 'text' or 'document_id'.")

    result = extract_requirements(text)
    audit.record("extract", actor=principal.api_key, tenant=principal.tenant,
                 requirements=result.stats["total"])
    return {
        "requirements": [r.__dict__ for r in result.requirements],
        "sections": result.sections,
        "deadlines": result.deadlines,
        "stats": result.stats,
    }


# ---------------- answer library ----------------
def _lib_dict(r) -> dict:
    return {"answer_id": r.answer_id, "tenant": r.tenant, "question": r.question,
            "answer": r.answer, "category": r.category, "tags": r.tags,
            "status": r.status, "source": r.source, "version": r.version,
            "usage_count": r.usage_count, "created_by": r.created_by,
            "created_at": r.created_at, "updated_at": r.updated_at}


@app.post("/library", status_code=201)
def library_create(req: LibraryCreateRequest, principal: Principal = Depends(authenticate)):
    require(principal, "ingest")
    rec = _library.add(tenant=principal.tenant, question=req.question,
                       answer=req.answer, embedder=_embedder,
                       category=req.category or categorize(req.question),
                       tags=req.tags, status=req.status, actor=principal.api_key)
    audit.record("library_create", actor=principal.api_key, tenant=principal.tenant,
                 answer_id=rec.answer_id, category=rec.category)
    return _lib_dict(rec)


@app.get("/library")
def library_list(limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0),
                 category: str | None = None, status: str | None = None,
                 tag: str | None = None, q: str | None = None,
                 principal: Principal = Depends(authenticate)):
    require(principal, "read")
    recs = [_lib_dict(r) for r in _library.list(
        principal.tenant, category=category, status=status, tag=tag, q=q)]
    return _paginate(recs, limit, offset)


@app.get("/library/{answer_id}")
def library_get(answer_id: str, principal: Principal = Depends(authenticate)):
    require(principal, "read")
    rec = _library.get(answer_id, principal.tenant)
    if not rec:
        raise HTTPException(404, "Answer not found")
    return _lib_dict(rec)


@app.patch("/library/{answer_id}")
def library_update(answer_id: str, req: LibraryUpdateRequest,
                   principal: Principal = Depends(authenticate)):
    require(principal, "ingest")
    rec = _library.update(answer_id, principal.tenant, embedder=_embedder,
                          **req.model_dump(exclude_unset=True))
    if not rec:
        raise HTTPException(404, "Answer not found")
    audit.record("library_update", actor=principal.api_key, tenant=principal.tenant,
                 answer_id=answer_id, version=rec.version)
    return _lib_dict(rec)


@app.delete("/library/{answer_id}")
def library_delete(answer_id: str, principal: Principal = Depends(authenticate)):
    require(principal, "ingest")
    if not _library.delete(answer_id, principal.tenant):
        raise HTTPException(404, "Answer not found")
    audit.record("library_delete", actor=principal.api_key,
                 tenant=principal.tenant, answer_id=answer_id)
    return {"deleted": answer_id}


@app.post("/library/match")
def library_match(req: LibraryMatchRequest, principal: Principal = Depends(authenticate)):
    """Dry-run matching: what approved answers would auto-fill this question?"""
    require(principal, "read")
    matches = _library.match(req.question, principal.tenant, _embedder, top_k=req.top_k)
    return {"question": req.question,
            "autofill_threshold": _settings.autofill_threshold,
            "matches": [{"answer_id": m.record.answer_id, "score": round(m.score, 3),
                         "would_autofill": m.score >= _settings.autofill_threshold,
                         "question": m.record.question, "answer": m.record.answer,
                         "category": m.record.category}
                        for m in matches]}


# ---------------- projects (RFP workspace) ----------------
@app.post("/projects", status_code=201)
def project_create(req: ProjectCreateRequest, principal: Principal = Depends(authenticate)):
    require(principal, "ingest")
    try:
        p = _projects.create(tenant=principal.tenant, name=req.name,
                             kind=req.kind, due_date=req.due_date,
                             actor=principal.api_key)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    audit.record("project_create", actor=principal.api_key, tenant=principal.tenant,
                 project_id=p.project_id, kind=p.kind)
    return p.to_dict(include_questions=False)


@app.get("/projects")
def project_list(limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0),
                 principal: Principal = Depends(authenticate)):
    require(principal, "read")
    items = [p.to_dict(include_questions=False) for p in _projects.list(principal.tenant)]
    return _paginate(items, limit, offset)


@app.get("/projects/{project_id}")
def project_get(project_id: str, principal: Principal = Depends(authenticate)):
    require(principal, "read")
    return _get_project_or_404(project_id, principal).to_dict()


@app.delete("/projects/{project_id}")
def project_delete(project_id: str, principal: Principal = Depends(authenticate)):
    require(principal, "manage")
    if not _projects.delete(project_id, principal.tenant):
        raise HTTPException(404, "Project not found")
    audit.record("project_delete", actor=principal.api_key,
                 tenant=principal.tenant, project_id=project_id)
    return {"deleted": project_id}


@app.post("/projects/{project_id}/import")
def project_import(project_id: str, req: ImportRequest,
                   principal: Principal = Depends(authenticate)):
    """Populate a project's question set.

    Sources (pick one): `questions` (explicit list), `text` (shred now), or
    `document_id` (shred a stored upload — the standard path after
    POST /documents/upload).
    """
    require(principal, "ingest")
    p = _get_project_or_404(project_id, principal)
    added = 0

    if req.questions:
        for text in req.questions:
            t = text.strip()
            if not t:
                continue
            q = ProjectQuestion(
                question_id=str(uuid4()), seq=len(p.questions) + 1, text=t,
                kind="question", category=categorize(t))
            q.history.append({"ts": _now(), "event": "imported",
                              "source": "manual_list", "actor": principal.api_key})
            p.questions.append(q)
            added += 1
    else:
        if req.text:
            source_text = req.text
            source_ref = "pasted_text"
        elif req.document_id:
            source_text = _find_doc_text(principal.tenant, req.document_id)
            if source_text is None:
                raise HTTPException(404, "Document not found")
            source_ref = req.document_id
        else:
            raise HTTPException(400, "Provide 'questions', 'text', or 'document_id'.")
        result = extract_requirements(source_text)
        for r in result.requirements:
            q = ProjectQuestion(
                question_id=str(uuid4()), seq=len(p.questions) + 1, text=r.text,
                section=r.section, category=r.category, kind=r.kind,
                mandatory=r.mandatory)
            # Provenance: record which upload this requirement was shredded from.
            q.history.append({"ts": _now(), "event": "imported",
                              "source": source_ref, "actor": principal.api_key})
            p.questions.append(q)
            added += 1
    if not added:
        raise HTTPException(422, "No questions/requirements could be extracted.")

    p.updated_at = _now()
    _projects.save(p)
    audit.record("project_import", actor=principal.api_key, tenant=principal.tenant,
                 project_id=project_id, questions_added=added)
    return {"project_id": project_id, "questions_added": added,
            "total_questions": len(p.questions), "progress": p.progress()}


def _run_batch_job(job_id: str, project_id: str, tenant: str,
                   only_pending: bool, actor: str) -> None:
    """Background worker for POST /projects/{id}/run?wait=false.

    The project is re-read in this thread (the request-scoped instance belongs
    to the caller); on_update persists every answered question and refreshes
    the job record, so progress is live and durable mid-run.
    """
    job = JOBS.get(job_id) or {}
    job.update({"job_id": job_id, "project_id": project_id, "tenant": tenant,
                "status": "running", "started_at": _now(), "processed": 0})
    JOBS.put(job_id, job)
    try:
        p = _projects.get(project_id, tenant)
        if not p:
            raise RuntimeError("Project not found")

        def on_update():
            _projects.save(p)
            job["processed"] += 1
            job["progress"] = p.progress()
            JOBS.put(job_id, job)

        summary = answer_project(
            p, embedder=_embedder, store=_store, llm=_llm, library=_library,
            tenant=tenant, threshold=_settings.grounding_threshold,
            autofill_threshold=_settings.autofill_threshold,
            top_k=_settings.top_k, private_only=tenant in _settings.private_only(),
            only_pending=only_pending, actor=actor, on_update=on_update)
        _projects.save(p)
        job.update({"status": "done", "summary": summary,
                    "progress": p.progress(), "finished_at": _now()})
        audit.record("project_run", actor=actor, tenant=tenant,
                     project_id=project_id, job_id=job_id, **summary)
    except Exception as e:  # noqa: BLE001
        job.update({"status": "failed", "error": str(e)[:500],
                    "finished_at": _now()})
    JOBS.put(job_id, job)


@app.post("/projects/{project_id}/run")
def project_run(project_id: str, req: RunRequest | None = None,
                principal: Principal = Depends(authenticate)):
    """Batch auto-answer: library reuse → grounded generation → flag unanswered.

    Default is synchronous (returns the full summary). Pass `wait=false` to run
    as a background job — the response is 202 with a job_id to poll at
    GET /jobs/{job_id}; progress is visible live and persisted, so long runs
    cannot time out the request.
    """
    require(principal, "ingest")
    p = _get_project_or_404(project_id, principal)
    if not p.questions:
        raise HTTPException(400, "Project has no questions — import first.")

    wait = req.wait if req else True
    only_pending = req.only_pending if req else True

    if not wait:
        job_id = str(uuid4())
        JOBS.put(job_id, {"job_id": job_id, "project_id": project_id,
                          "tenant": principal.tenant, "status": "queued",
                          "processed": 0, "created_at": _now()})
        threading.Thread(
            target=_run_batch_job, daemon=True,
            args=(job_id, project_id, principal.tenant, only_pending,
                  principal.api_key)).start()
        return {"job_id": job_id, "status": "queued", "poll": f"/jobs/{job_id}"}

    def _persist():
        _projects.save(p)

    summary = answer_project(
        p, embedder=_embedder, store=_store, llm=_llm, library=_library,
        tenant=principal.tenant, threshold=_settings.grounding_threshold,
        autofill_threshold=_settings.autofill_threshold, top_k=_settings.top_k,
        private_only=_private_only(principal),
        only_pending=only_pending, actor=principal.api_key,
        on_update=_persist)
    _projects.save(p)
    audit.record("project_run", actor=principal.api_key, tenant=principal.tenant,
                 project_id=project_id, **summary)
    return {"project_id": project_id, "summary": summary, "progress": p.progress()}


@app.get("/jobs/{job_id}")
def job_status(job_id: str, principal: Principal = Depends(authenticate)):
    """Poll a background batch-run job: queued → running → done | failed.

    `progress` carries live per-status counts while running; `summary` is the
    final batch outcome once done. Jobs are persisted — one left "running"
    across a restart is reported as "interrupted".
    """
    require(principal, "read")
    job = JOBS.get(job_id)
    if not job or job.get("tenant") != principal.tenant:
        raise HTTPException(404, "Job not found")
    return job


@app.get("/projects/{project_id}/analyze")
def project_analyze(project_id: str, principal: Principal = Depends(authenticate)):
    """Go/no-go: fit score, library coverage, mandatory gaps, red flags."""
    require(principal, "read")
    p = _get_project_or_404(project_id, principal)
    return analyze_fit(p, library=_library, embedder=_embedder,
                       tenant=principal.tenant,
                       autofill_threshold=_settings.autofill_threshold)


@app.get("/projects/{project_id}/matrix")
def project_matrix(project_id: str, principal: Principal = Depends(authenticate)):
    """Compliance matrix: every requirement, status, confidence, evidence."""
    require(principal, "read")
    return compliance_matrix(_get_project_or_404(project_id, principal))


@app.post("/projects/{project_id}/questions/{question_id}/answer")
def question_manual_answer(project_id: str, question_id: str, req: ManualAnswerRequest,
                           principal: Principal = Depends(authenticate)):
    require(principal, "ingest")
    p = _get_project_or_404(project_id, principal)
    q = _get_question_or_404(p, question_id)
    q.answer = req.answer
    q.answer_source = "manual"
    q.status = "drafted"
    q.history.append({"ts": _now(), "event": "manual_answer", "actor": principal.api_key})
    p.updated_at = _now()
    _projects.save(p)
    audit.record("question_answer", actor=principal.api_key, tenant=principal.tenant,
                 project_id=project_id, question_id=question_id, source="manual")
    return q.to_dict()


@app.post("/projects/{project_id}/questions/{question_id}/assign")
def question_assign(project_id: str, question_id: str, req: AssignRequest,
                    principal: Principal = Depends(authenticate)):
    """Route a question to an SME — commercial tools' assignment workflow."""
    require(principal, "ingest")
    p = _get_project_or_404(project_id, principal)
    q = _get_question_or_404(p, question_id)
    q.assignee = req.assignee
    q.history.append({"ts": _now(), "event": "assigned",
                      "assignee": req.assignee, "actor": principal.api_key})
    p.updated_at = _now()
    _projects.save(p)
    audit.record("question_assign", actor=principal.api_key, tenant=principal.tenant,
                 project_id=project_id, question_id=question_id, assignee=req.assignee)
    return q.to_dict()


@app.post("/projects/{project_id}/questions/{question_id}/review")
def question_review(project_id: str, question_id: str, req: QuestionReviewRequest,
                    principal: Principal = Depends(authenticate)):
    """Human-in-the-loop sign-off per question (reviewer role required)."""
    require(principal, "review")
    p = _get_project_or_404(project_id, principal)
    q = _get_question_or_404(p, question_id)
    if req.decision not in {"approved", "rejected"}:
        raise HTTPException(400, "decision must be 'approved' or 'rejected'")
    q.status = req.decision
    q.reviewed_by = principal.api_key
    q.history.append({"ts": _now(), "event": "reviewed", "decision": req.decision,
                      "comment": req.comment, "actor": principal.api_key})
    p.updated_at = _now()
    _projects.save(p)
    audit.record("question_review", actor=principal.api_key, tenant=principal.tenant,
                 project_id=project_id, question_id=question_id, decision=req.decision)
    return q.to_dict()


@app.post("/projects/{project_id}/questions/{question_id}/promote", status_code=201)
def question_promote(project_id: str, question_id: str,
                     principal: Principal = Depends(authenticate)):
    """Feedback loop: push an approved question's answer into the library so the
    next RFP auto-fills it. The mechanism that makes every RFP easier."""
    require(principal, "ingest")
    p = _get_project_or_404(project_id, principal)
    q = _get_question_or_404(p, question_id)
    if q.status != "approved" or not q.answer:
        raise HTTPException(400, "Only approved questions with answers can be promoted.")
    rec = _library.add(tenant=principal.tenant, question=q.text, answer=q.answer,
                       embedder=_embedder, category=q.category,
                       tags=[f"project:{p.name}"], status="approved",
                       source="promoted", actor=principal.api_key)
    q.library_id = rec.answer_id
    q.history.append({"ts": _now(), "event": "promoted_to_library",
                      "answer_id": rec.answer_id, "actor": principal.api_key})
    _projects.save(p)
    audit.record("question_promote", actor=principal.api_key, tenant=principal.tenant,
                 project_id=project_id, question_id=question_id, answer_id=rec.answer_id)
    return {"answer_id": rec.answer_id, "library": _lib_dict(rec)}


@app.get("/projects/{project_id}/export")
def project_export(project_id: str, format: str = Query("json", pattern="^(json|csv|markdown|docx)$"),
                   principal: Principal = Depends(authenticate)):
    """Submission-ready export: JSON | CSV answer matrix | Markdown | Word .docx."""
    require(principal, "read")
    p = _get_project_or_404(project_id, principal)
    audit.record("project_export", actor=principal.api_key, tenant=principal.tenant,
                 project_id=project_id, format=format)
    if format == "json":
        return export_json(p)
    if format == "csv":
        return PlainTextResponse(
            export_csv(p), media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{p.name}-answers.csv"'})
    if format == "markdown":
        return PlainTextResponse(
            export_markdown(p), media_type="text/markdown",
            headers={"Content-Disposition": f'attachment; filename="{p.name}-proposal.md"'})
    return Response(render_docx(export_docx_pages(p)),
                    media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": f'attachment; filename="{p.name}-proposal.docx"'})


# ---------------- semantic search ----------------
@app.get("/search")
def search(q: str = Query(..., min_length=1), top_k: int = Query(5, ge=1, le=50),
           principal: Principal = Depends(authenticate)):
    """Direct semantic search over the tenant corpus — the "find it fast" endpoint."""
    require(principal, "read")
    vec = _embedder.embed([q])[0]
    hits = _store.search(vec, tenant=principal.tenant, top_k=top_k)
    return {"query": q, "count": len(hits),
            "hits": [{"doc_id": h.doc.doc_id, "title": h.doc.title,
                      "source_type": h.doc.source_type, "score": round(h.score, 3),
                      "snippet": h.doc.text[:300], "metadata": h.doc.metadata}
                     for h in hits]}


# ---------------- knowledge graph (entities + provenance lineage) ----------------
@app.get("/knowledge/entities")
def knowledge_entities(principal: Principal = Depends(authenticate)):
    """Entity index — every named thing (SOC 2, GDPR, SAML, …) found in the
    corpus, the answer library, and project questions, with links back to the
    objects that mention it. Derived at query time; no separate ontology store.
    """
    require(principal, "read")
    index: dict[str, dict] = {}

    def bump(name: str, ref: dict) -> None:
        e = index.setdefault(name, {"entity": name, "count": 0,
                                    "docs": [], "library": [], "questions": []})
        e["count"] += 1
        if ref["kind"] == "doc" and ref["id"] not in e["docs"]:
            e["docs"].append(ref["id"])
        elif ref["kind"] == "library" and ref["id"] not in e["library"]:
            e["library"].append(ref["id"])
        elif ref["kind"] == "question":
            if ref not in e["questions"]:
                e["questions"].append({"project_id": ref["project_id"],
                                       "question_id": ref["id"]})

    for d in _store.all(tenant=principal.tenant):
        for name in d.metadata.get("entities", []):
            bump(name, {"kind": "doc", "id": d.doc_id})
    for r in _library.list(principal.tenant):
        for name in extract_entities(f"{r.question} {r.answer}"):
            bump(name, {"kind": "library", "id": r.answer_id})
    for p in _projects.list(principal.tenant):
        for q in p.questions:
            for name in extract_entities(q.text):
                bump(name, {"kind": "question", "id": q.question_id,
                            "project_id": p.project_id})

    items = sorted(index.values(), key=lambda e: -e["count"])
    return {"count": len(items), "items": items}


@app.get("/knowledge/lineage/{kind}/{obj_id}")
def knowledge_lineage(kind: str, obj_id: str,
                      principal: Principal = Depends(authenticate)):
    """Provenance graph around one object — question | library | artifact |
    document. Every edge is reconstructed from real state (citations, history,
    library links, upload parents) — nothing inferred."""
    require(principal, "read")
    g = build_lineage(kind, obj_id, principal.tenant,
                      store=_store, library=_library, projects=_projects,
                      artifacts=ARTIFACTS)
    if g is None:
        raise HTTPException(404, f"{kind} '{obj_id}' not found or unknown kind "
                               "(use question|library|artifact|document)")
    return g


# ---------------- grounded query + artifact review ----------------
@app.post("/query")
def query(req: QueryRequest, principal: Principal = Depends(authenticate)):
    require(principal, "query")
    result = run_grounded_query(
        req.query, tenant=principal.tenant,
        embedder=_embedder, store=_store, llm=_llm,
        threshold=_settings.grounding_threshold, top_k=_settings.top_k,
        private_only=_private_only(principal),
    )
    audit.record("query", actor=principal.api_key, tenant=principal.tenant,
                 grounded=result.grounded, grounding_score=result.grounding_score,
                 provider=result.provider, query=req.query[:200])

    if not result.grounded:
        return {"grounded": False, "artifact": None, "message": result.message,
                "grounding_score": result.grounding_score}

    artifact = {
        "artifact_id": str(uuid4()),
        "tenant": principal.tenant,
        "kind": req.kind,
        "statement": result.statement,
        "citations": [c.__dict__ for c in result.citations],
        "grounding_score": result.grounding_score,
        "coverage": result.coverage,
        "provider": result.provider,
        "model": result.model,
        "status": ArtifactStatus.PROPOSED.value,
        "reviewed_by": None,
    }
    ARTIFACTS[artifact["artifact_id"]] = artifact
    return {"grounded": True, "artifact": artifact, "message": result.message}


@app.post("/artifacts/{artifact_id}/review")
def review(artifact_id: str, req: ReviewRequest, principal: Principal = Depends(authenticate)):
    require(principal, "review")
    art = ARTIFACTS.get(artifact_id)
    if not art or art["tenant"] != principal.tenant:
        raise HTTPException(404, "Artifact not found")
    if req.decision not in (ArtifactStatus.APPROVED, ArtifactStatus.REJECTED):
        raise HTTPException(400, "decision must be approved or rejected")
    art["status"] = req.decision.value
    art["reviewed_by"] = principal.api_key
    ARTIFACTS.put(artifact_id, art)
    audit.record("review", actor=principal.api_key, tenant=principal.tenant,
                 artifact_id=artifact_id, decision=req.decision.value)
    return art


@app.get("/artifacts")
def list_artifacts(limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0),
                   principal: Principal = Depends(authenticate)):
    require(principal, "read")
    items = [a for a in ARTIFACTS.values() if a["tenant"] == principal.tenant]
    return _paginate(items, limit, offset)


# ---------------- metrics + audit ----------------
@app.get("/metrics")
def metrics(principal: Principal = Depends(authenticate)):
    require(principal, "metrics")
    items = [a for a in ARTIFACTS.values() if a["tenant"] == principal.tenant]
    total = len(items)
    approved = sum(1 for a in items if a["status"] == "approved")
    avg_grounding = round(sum(a["grounding_score"] for a in items) / total, 3) if total else 0.0
    projects = _projects.list(principal.tenant)
    all_q = [q for p in projects for q in p.questions]
    return {
        "tenant": principal.tenant,
        "documents": _store.count(tenant=principal.tenant),
        "library_answers": _library.count(principal.tenant),
        "library_reuse_total": sum(r.usage_count for r in _library.list(principal.tenant)),
        "projects": len(projects),
        "project_questions": len(all_q),
        "project_questions_approved": sum(1 for q in all_q if q.status == "approved"),
        "artifacts_total": total,
        "artifacts_approved": approved,
        "approval_rate": round(approved / total, 3) if total else 0.0,
        "avg_grounding_score": avg_grounding,
        "active_provider": _llm.name,
    }


@app.get("/audit")
def get_audit(principal: Principal = Depends(authenticate)):
    require(principal, "read")
    return {"entries": audit.entries(tenant=principal.tenant)}


# ---------------- React SPA (ui/dist) — served under /app ----------------
# Mounted LAST so every API route above wins. The SPA uses basename "/app",
# so client routes (/app/projects, /app/library…) never collide with the API.
_static = _settings.ui_static_dir
_index = os.path.join(_static, "index.html")
_assets = os.path.join(_static, "assets")

if os.path.isdir(_assets):
    app.mount("/app/assets", StaticFiles(directory=_assets), name="ui-assets")


@app.get("/", include_in_schema=False)
def spa_root():
    return RedirectResponse("/app") if os.path.isfile(_index) else {
        "service": "RFPilot — AI RFP/RFI Response Platform", "docs": "/docs",
        "ui": "not built — run `npm run build` in ui/ or set UI_STATIC_DIR"}


@app.get("/app", include_in_schema=False)
@app.get("/app/{path:path}", include_in_schema=False)
def spa(path: str = ""):
    if not os.path.isfile(_index):
        raise HTTPException(404, "UI not built — run `npm run build` in ui/ or set UI_STATIC_DIR")
    return FileResponse(_index)
