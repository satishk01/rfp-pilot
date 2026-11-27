"""Project workspace — an RFP/RFI as a first-class, multi-user object.

This is the operating model commercial platforms converge on:

  Project (the RFP) ──> QuestionSet (shredded requirements, categorized,
                        mandatory-flagged, sectioned, assignable to SMEs)
                    ──> Batch run (library-first auto-fill, then grounded
                        generation; unanswered flagged for humans)
                    ──> Review (per-question approve/reject — human in the loop)
                    ──> Promote (approved answers flow back into the library —
                        the feedback loop that makes every RFP easier)
                    ──> Compliance matrix + go/no-go + export

Statuses per question: pending -> drafted -> approved | rejected
                                          -> unanswered (no evidence — SME needed)

Answer provenance is explicit (`answer_source`): "library" means approved wording
reused verbatim; "generated" means a grounded draft from corpus evidence —
reviewers can see exactly what they're approving.
"""
from __future__ import annotations

import csv
import io
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from uuid import uuid4

from discovery.core.grounding import run_grounded_query
from discovery.core.library import AnswerLibrary
from discovery.core.persistence import JsonTable, open_state_db
from discovery.providers.base import EmbeddingProvider, LLMProvider
from discovery.retrieval.base import VectorStore

VALID_KINDS = {"rfp", "rfi", "rfq", "ddq", "security_questionnaire", "questionnaire"}
VALID_QSTATUS = {"pending", "drafted", "unanswered", "approved", "rejected"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# --------------------------------------------------------------------------- #
# Models
# --------------------------------------------------------------------------- #
@dataclass
class ProjectQuestion:
    question_id: str
    seq: int
    text: str
    section: str = "General"
    category: str = "general"
    kind: str = "question"           # question | requirement
    mandatory: bool = False
    status: str = "pending"
    answer: str | None = None
    answer_source: str | None = None  # library | generated | manual
    confidence: float = 0.0
    citations: list[dict] = field(default_factory=list)
    library_id: str | None = None
    assignee: str | None = None
    reviewed_by: str | None = None
    history: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Project:
    project_id: str
    tenant: str
    name: str
    kind: str = "rfp"
    status: str = "open"             # open | in_progress | submitted | closed
    due_date: str | None = None
    created_by: str = ""
    created_at: str = ""
    updated_at: str = ""
    questions: list[ProjectQuestion] = field(default_factory=list)

    def progress(self) -> dict:
        total = len(self.questions)
        by_status: dict[str, int] = {}
        for q in self.questions:
            by_status[q.status] = by_status.get(q.status, 0) + 1
        answered = sum(by_status.get(s, 0) for s in ("drafted", "approved", "rejected"))
        return {
            "total_questions": total,
            "by_status": by_status,
            "answered": answered,
            "completion_pct": round(100.0 * by_status.get("approved", 0) / total, 1) if total else 0.0,
            "draft_coverage_pct": round(100.0 * answered / total, 1) if total else 0.0,
        }

    def to_dict(self, *, include_questions: bool = True) -> dict:
        d = {
            "project_id": self.project_id,
            "tenant": self.tenant,
            "name": self.name,
            "kind": self.kind,
            "status": self.status,
            "due_date": self.due_date,
            "created_by": self.created_by,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "progress": self.progress(),
        }
        if include_questions:
            d["questions"] = [q.to_dict() for q in self.questions]
        return d


def _to_project(payload: dict) -> Project:
    d = {k: payload[k] for k in Project.__dataclass_fields__ if k != "questions"}
    d["questions"] = [ProjectQuestion(
        **{k: q[k] for k in ProjectQuestion.__dataclass_fields__})
        for q in payload.get("questions", [])]
    return Project(**d)


class ProjectStore:
    """Persistent project store (SQLite via JsonTable).

    `state_path=None` runs in-memory (tests/offline default); a file path makes
    projects durable across restarts. Mutated projects are written back with
    `save(p)` — endpoints call it after every state change, and the batch
    runner calls it per-question so progress survives a crash mid-run.
    """

    def __init__(self, state_path: str | None = None,
                 db=None, table: str = "projects"):
        self._projects = JsonTable(db or open_state_db(state_path), table)

    def save(self, p: Project) -> None:
        self._projects.put(p.project_id, asdict(p))

    def create(self, *, tenant: str, name: str, kind: str = "rfp",
               due_date: str | None = None, actor: str = "") -> Project:
        if kind not in VALID_KINDS:
            raise ValueError(f"kind must be one of {sorted(VALID_KINDS)}")
        p = Project(project_id=str(uuid4()), tenant=tenant, name=name.strip(),
                    kind=kind, due_date=due_date, created_by=actor,
                    created_at=_now(), updated_at=_now())
        self.save(p)
        return p

    def get(self, project_id: str, tenant: str) -> Project | None:
        payload = self._projects.get(project_id)
        if not payload:
            return None
        p = _to_project(payload)
        return p if p.tenant == tenant else None

    def list(self, tenant: str) -> list[Project]:
        projects = [_to_project(p) for p in self._projects.values()]
        return sorted((p for p in projects if p.tenant == tenant),
                      key=lambda p: p.created_at, reverse=True)

    def delete(self, project_id: str, tenant: str) -> bool:
        p = self.get(project_id, tenant)
        return bool(p) and self._projects.delete(project_id)


# --------------------------------------------------------------------------- #
# Batch auto-answer — the flagship workflow
# --------------------------------------------------------------------------- #
def answer_project(
    project: Project,
    *,
    embedder: EmbeddingProvider,
    store: VectorStore,
    llm: LLMProvider,
    library: AnswerLibrary,
    tenant: str,
    threshold: float,
    autofill_threshold: float,
    top_k: int,
    private_only: bool,
    only_pending: bool = True,
    actor: str = "system",
    on_update=None,
) -> dict:
    """Answer every eligible question: library reuse first, then grounded draft.

    Order matters commercially: a reused *approved* answer is always preferable
    to a fresh generation — it's vetted wording. Only questions with no strong
    library match go through generation. Confidence decides the badge; nothing
    is submitted without human review regardless.

    `on_update` (optional) is invoked after every question — the async job
    runner uses it to persist progress and report live status, so a long batch
    survives a restart mid-flight and shows real-time progress.
    A provider outage marks the question unanswered instead of aborting the
    batch — SMEs still see the failure and can retry.
    """
    summary = {"answered_library": 0, "answered_generated": 0,
               "unanswered": 0, "skipped": 0, "errors": 0,
               "boundary_refused": False}

    def _tick():
        if on_update:
            on_update()

    for q in project.questions:
        if only_pending and q.status not in {"pending", "unanswered"}:
            summary["skipped"] += 1
            _tick()
            continue

        # 1. Reuse approved library wording when it matches strongly.
        match = library.best(q.text, tenant, embedder)
        if match and match.score >= autofill_threshold:
            q.answer = match.record.answer
            q.answer_source = "library"
            q.library_id = match.record.answer_id
            q.confidence = round(match.score, 3)
            q.status = "drafted"
            q.citations = [{"doc_id": match.record.answer_id,
                            "title": "Answer library",
                            "snippet": match.record.question[:200],
                            "score": round(match.score, 3)}]
            match.record.usage_count += 1
            library.save(match.record)
            q.history.append({"ts": _now(), "event": "auto_filled_from_library",
                              "library_id": match.record.answer_id,
                              "score": round(match.score, 3), "actor": actor})
            summary["answered_library"] += 1
            _tick()
            continue

        # 2. Otherwise, grounded generation from the tenant corpus. A provider
        # failure (Ollama down, Bedrock timeout, …) flags the question for a
        # human rather than aborting the whole batch.
        try:
            result = run_grounded_query(
                q.text, tenant=tenant, embedder=embedder, store=store, llm=llm,
                threshold=threshold, top_k=top_k, private_only=private_only)
        except Exception as e:  # noqa: BLE001
            q.status = "unanswered"
            q.history.append({"ts": _now(), "event": "provider_error",
                              "message": str(e)[:300], "actor": actor})
            summary["unanswered"] += 1
            summary["errors"] += 1
            _tick()
            continue
        if result.grounded:
            q.answer = result.statement
            q.answer_source = "generated"
            q.confidence = result.grounding_score
            q.status = "drafted"
            q.citations = [c.__dict__ for c in result.citations]
            q.history.append({"ts": _now(), "event": "draft_generated",
                              "score": result.grounding_score,
                              "provider": result.provider, "actor": actor})
            summary["answered_generated"] += 1
        else:
            q.status = "unanswered"
            q.confidence = result.grounding_score
            q.history.append({"ts": _now(), "event": "no_evidence",
                              "message": result.message[:200], "actor": actor})
            summary["unanswered"] += 1
            if "private data boundary" in result.message:
                summary["boundary_refused"] = True
        _tick()

    project.status = "in_progress"
    project.updated_at = _now()
    return summary


# --------------------------------------------------------------------------- #
# Compliance matrix + go/no-go
# --------------------------------------------------------------------------- #
def compliance_matrix(project: Project) -> dict:
    """Requirement-by-requirement traceability, grouped by section.

    The artifact proposal managers live in: every extracted requirement, its
    category, mandatory flag, current answer status, and the evidence behind it.
    """
    sections: dict[str, list[dict]] = {}
    for q in project.questions:
        sections.setdefault(q.section, []).append({
            "seq": q.seq,
            "question_id": q.question_id,
            "requirement": q.text,
            "kind": q.kind,
            "category": q.category,
            "mandatory": q.mandatory,
            "status": q.status,
            "answer_source": q.answer_source,
            "confidence": q.confidence,
            "assignee": q.assignee,
            "citations": len(q.citations),
        })
    mandatory_open = [q.text for q in project.questions
                      if q.mandatory and q.status in {"pending", "unanswered"}]
    return {
        "project_id": project.project_id,
        "name": project.name,
        "progress": project.progress(),
        "sections": sections,
        "mandatory_open": mandatory_open,
        "mandatory_open_count": len(mandatory_open),
    }


def analyze_fit(project: Project, *, library: AnswerLibrary,
                embedder: EmbeddingProvider, tenant: str,
                autofill_threshold: float) -> dict:
    """Go/no-go support: how well does existing knowledge cover this RFP?

    Runs *before* a full batch: estimates auto-fill coverage from the library,
    surfaces red flags (tight deadline, heavy mandatory load, sections with no
    coverage), and gives a 0–100 fit score — the bid/no-bid signal commercial
    tools (SiftHub, CRM.me) provide at intake.
    """
    total = len(project.questions)
    flags: list[dict] = []
    coverage = 0
    covered_ids: set[str] = set()
    category_cov: dict[str, dict[str, int]] = {}

    for q in project.questions:
        m = library.best(q.text, tenant, embedder)
        covered = bool(m and m.score >= autofill_threshold)
        coverage += covered
        if covered:
            covered_ids.add(q.question_id)
        cat = category_cov.setdefault(q.category, {"total": 0, "covered": 0})
        cat["total"] += 1
        cat["covered"] += covered

    mandatory = [q for q in project.questions if q.mandatory]
    mandatory_uncovered = sum(1 for q in mandatory if q.question_id not in covered_ids)

    if total == 0:
        flags.append({"severity": "high", "flag": "No questions extracted — import requirements before analysis."})
    if mandatory and mandatory_uncovered / len(mandatory) > 0.5:
        flags.append({"severity": "high",
                      "flag": f"{mandatory_uncovered}/{len(mandatory)} mandatory requirements have no library coverage."})
    weak_cats = [c for c, s in category_cov.items()
                 if s["total"] >= 3 and s["covered"] / s["total"] < 0.25]
    for c in weak_cats:
        flags.append({"severity": "medium",
                      "flag": f"Category '{c}' has thin coverage ({category_cov[c]['covered']}/{category_cov[c]['total']})."})

    deadline_flag = None
    if project.due_date:
        try:
            due = datetime.fromisoformat(project.due_date.replace("Z", "+00:00"))
            days = (due - datetime.now(timezone.utc)).days
            deadline_flag = days
            if days < 0:
                flags.append({"severity": "high", "flag": f"Deadline passed {-days} day(s) ago."})
            elif days < 7:
                flags.append({"severity": "high", "flag": f"Due in {days} day(s) — aggressive timeline."})
            elif days < 14:
                flags.append({"severity": "medium", "flag": f"Due in {days} days."})
        except ValueError:
            flags.append({"severity": "low", "flag": f"Unparseable due_date '{project.due_date}'."})

    fit = round(100.0 * coverage / total) if total else 0
    return {
        "project_id": project.project_id,
        "fit_score": fit,
        "recommendation": ("bid" if fit >= 60 else "review" if fit >= 30 else "likely_no_bid"),
        "library_coverage": {"covered": coverage, "total": total},
        "category_coverage": category_cov,
        "mandatory": {"total": len(mandatory), "uncovered": mandatory_uncovered},
        "days_until_due": deadline_flag,
        "red_flags": flags,
    }


# --------------------------------------------------------------------------- #
# Export
# --------------------------------------------------------------------------- #
def export_json(project: Project) -> dict:
    return project.to_dict(include_questions=True)


def export_csv(project: Project) -> str:
    """Answer-matrix CSV — the format procurement teams paste back into Excel."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Seq", "Section", "Category", "Mandatory", "Requirement",
                "Status", "Answer", "Answer Source", "Confidence", "Citations"])
    for q in project.questions:
        w.writerow([q.seq, q.section, q.category,
                    "Yes" if q.mandatory else "No", q.text, q.status,
                    q.answer or "", q.answer_source or "",
                    q.confidence,
                    "; ".join(c.get("title", "") for c in q.citations)])
    return buf.getvalue()


def export_markdown(project: Project) -> str:
    """A submission-ready proposal draft in Markdown."""
    lines = [f"# {project.name}", "",
              f"_Kind: {project.kind.upper()} · Status: {project.status} · "
              f"Generated { _now() }_", ""]
    current = None
    for q in project.questions:
        if q.section != current:
            current = q.section
            lines += ["", f"## {current}", ""]
        lines.append(f"**{q.seq}. {q.text}**")
        lines.append("")
        lines.append(q.answer or "_Not yet answered._")
        if q.citations:
            src = ", ".join(f"{c.get('title', 'source')} ({c.get('score', 0):.2f})"
                            for c in q.citations)
            lines.append(f"\n<sub>Sources: {src}</sub>")
        lines.append("")
    return "\n".join(lines)


def export_docx_pages(project: Project) -> list[dict]:
    """Structure for core.documents.render_docx — a Word answer package."""
    blocks = []
    current = None
    for q in project.questions:
        heading = q.section if q.section != current else None
        current = q.section
        paras = [f"{q.seq}. {q.text}", "", q.answer or "Not yet answered."]
        if q.citations:
            paras.append("Sources: " + ", ".join(c.get("title", "") for c in q.citations))
        paras.append("")
        blocks.append({"heading": heading, "paragraphs": paras})
    return [{"title": project.name, "blocks": blocks}]
